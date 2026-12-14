#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Check the isolated native pair and run the public documents and edit trace."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile

if __package__:
    from . import bench, build_twins as native
else:
    import bench
    import build_twins as native


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_install(root):
    build = json.loads((root / "build.json").read_text())
    require(build["upstream"] == json.loads(native.PIN.read_text()), "Different upstream pin")
    require(native.sha(root / "formats/lualatex.fmt") == build["format_sha256"],
            "Generated format changed")
    launchers = {}
    for role, name in native.PROGRAMS.items():
        item = build["binaries"][role]
        binary = root / "bin" / name
        launcher = root / "bin" / (role + "-lualatex")
        require(not binary.is_symlink() and native.sha(binary) == item["sha256"],
                f"Wrong {role} binary")
        require(native.sha(root / role / "texk/web2c/luahbtex") == item["sha256"],
                f"Wrong {role} build tree")
        require(native.sha(launcher) == item["launcher_sha256"], f"Wrong {role} launcher")
        launchers[role] = str(launcher)
    require(not (root / "bin/luahbtex").samefile(root / "bin/novatex"),
            "Reference and candidate share one executable")
    return launchers, build


def observe(root, folder):
    values = dict(line.split("=", 1) for line in (folder / "main.lookup").read_text().splitlines())
    require(values["program"] == "lualatex" and values["engine"] == "luahbtex",
            "Wrong Kpathsea name or engine")
    cache = root / "cache"
    require(Path(values["cache"]).resolve() == cache, "Unexpected cache search path")
    recorder = (folder / "main.fls").read_text().splitlines()
    reads = [(folder / s[6:]).resolve() for s in recorder if s.startswith("INPUT ")]
    formats = {p for p in reads if p.suffix == ".fmt"}
    require(formats == {root / "formats/lualatex.fmt"}, "Wrong loaded format")
    caches = {p for p in reads if p.name == "lmroman10-regular.luc"}
    require(len(caches) == 1 and next(iter(caches)).is_relative_to(cache),
            "No isolated Latin Modern font cache read")
    paths = {k: (folder / values[k]).resolve() for k in ("class", "module", "font")}
    require(all(paths[key] in reads for key in ("class", "module")), "Kpathsea input mismatch")
    log = (folder / "main.log").read_text(errors="replace").replace("\n", "")
    require(f'<{values["font"]}>' in log, "Expected the resolved font in the PDF")
    paths.update(cache=next(iter(caches)), format=next(iter(formats)))
    return paths, {key: {"name": p.name, "sha256": native.sha(p)} for key, p in paths.items()}


def probe(root, launchers):
    source = (bench.WORKLOADS / "lookup.tex").read_bytes()
    # Separate the initial cache fill from the two observed reads.
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        bench.compile_document(launchers["reference"], source, Path(tmp))
    results = {}
    for role, binary in launchers.items():
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            folder = Path(tmp)
            row = bench.compile_document(binary, source, folder)
            row.update(bench.fingerprint(folder / "main.pdf", 120))
            paths, inputs = observe(root, folder)
            results[role] = inputs
            if role == "reference":
                baseline, reference = paths, row
            else:
                require(paths == baseline and inputs == results["reference"], "Lookup mismatch")
                require(not bench.differences(reference, row), "Lookup PDF mismatch")
    return results


def check_pair(ref, candidate, manifests, fmt, case="pair"):
    key = ref["manifest_sha256"]
    require(key == candidate["manifest_sha256"], f"Different TeX inputs or read order for {case}")
    require(bench.measurements.digest(manifests[key]) == key, "Invalid manifest digest")
    formats = [f["sha256"] for f in manifests[key]["files"] if f["kind"] == "format"]
    require(formats == [fmt], "Unexpected format in benchmark")


def check(root, output, *, candidate=None, check_sample=None, suite_jobs=1):
    require(suite_jobs in (1, 2), "Use one or two correctness workers")
    launchers, build = verify_install(root)
    if candidate:
        launchers["candidate"] = candidate
    out = native.destination(output)
    lookups = probe(root, launchers)
    print("Kpathsea, format, Lua, font and cache lookups agree", flush=True)

    def run_suite(suite):
        target = out / (suite + ".json")
        # First-use Lua font loading can consume extra files. The harness
        # checks all warmup PDFs too. Compare read order after both have run.
        runner = (["bench_edits.py"] if suite == "edits" else
                  ["bench.py", "--case", suite, "--warmups", "1"])
        subprocess.run([sys.executable, *runner, "--reference", launchers["reference"],
                        "--candidate", launchers["candidate"], "--output", target],
                       cwd=native.ROOT / "tools", check=True)
        return target

    # The initial pristine run stays serial to prime the common font cache.
    # Only overlap separate correctness suites, never the members of a pair.
    suites = (*bench.SUITES, "edits")
    if suite_jobs == 1:
        targets = map(run_suite, suites)
    else:
        print("Independent correctness suites, 2 workers. Ignore timings.", flush=True)
        with ThreadPoolExecutor(max_workers=2) as pool:
            targets = list(pool.map(run_suite, suites))
    reports = {}
    for suite, target in zip(suites, targets, strict=True):
        report = json.loads(target.read_text())
        fmt = build["format_sha256"]
        if suite == "edits":
            steps = report["runs"][0]["steps"]
            require(len(steps) == 6, "Incomplete edit trace")
            for item in steps:
                rows = item["builds"]
                check_pair(rows["clean"], rows["retained"], report["manifests"], fmt, item["step"])
            if check_sample:
                for item in [report["runs"][0]["seed"], *steps]:
                    for name, row in item["builds"].items():
                        check_sample(row, name == "retained", item["step"])
        else:
            expected = bench.SUITES[suite]
            require([c["case"] for c in report["cases"]] == expected, "Incomplete fresh cases")
            for case in report["cases"]:
                rows = case["results"]
                check_pair(rows["reference"]["samples"][0], rows["candidate"]["samples"][0],
                           case["manifests"], fmt, case["case"])
                if check_sample:
                    for name, values in rows.items():
                        for row in values["warmup_samples"] + values["samples"]:
                            check_sample(row, name == "candidate", case["case"])
        reports[suite] = native.sha(target)
    verify_install(root)
    bench.save_report({"build_sha256": native.sha(root / "build.json"), "lookup": lookups,
                       "reports_sha256": reports}, out / "verified.json")
    print("All twin checks passed", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--output", type=Path, default=native.ROOT / "out/twin-checks")
    args = parser.parse_args()
    try:
        check(args.build.resolve(), args.output)
    except (OSError, KeyError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"Twin check failed. {exc}")


if __name__ == "__main__":
    main()
