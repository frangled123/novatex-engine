#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Check timing switches or run a balanced, three-way full-document experiment."""

import argparse
import itertools
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile

if __package__:
    from . import bench, build_profile, build_twins as native, check_twins, measurements
else:
    import bench
    import build_profile
    import build_twins as native
    import check_twins
    import measurements


def engines(twins, profile, *, name="profile", diff=build_profile.PATCH, files=build_profile.FILES):
    paths, baseline = check_twins.verify_install(twins)
    manifest = json.loads((profile / (name + ".json")).read_text())
    if (manifest["baseline_sha256"] != native.sha(twins / "build.json")
            or manifest["patches"] != build_profile.patch_series(diff, files)
            or manifest["upstream"] != baseline["upstream"]):
        raise ValueError(f"Rebuild the {name} binary for these twins and patch series")
    binary = profile / "bin/novatex"
    if (native.sha(binary) != manifest["binary"]["sha256"]
            or native.sha(profile / "candidate/texk/web2c/luahbtex") != native.sha(binary)
            or native.sha(binary) == baseline["binaries"]["reference"]["sha256"]):
        raise ValueError(f"Unexpected {name} executable")
    result = {"reference": paths["reference"]}
    for mode in ("default", "off", "on"):
        path = profile / "bin" / (mode + "-lualatex")
        if native.sha(path) != manifest["launchers"][mode]:
            raise ValueError(f"Wrong launcher for {mode}")
        result[mode] = str(path)
    return result, baseline["format_sha256"]


def check_sample(sample, enabled, case=None):
    passes = [p for p in sample["processes"] if p["tool"] != "bibtex"]
    if not passes or len(passes) != sample["passes"]:
        raise RuntimeError("Missing engine process")
    for process in passes:
        profile = process.get("profile")
        if (profile is not None) != enabled:
            raise RuntimeError("Missing or unsolicited profile")
        if not enabled:
            continue
        functions = profile["functions"]
        for key in ("lua_initialize", "load_fmt_file", "main_control", "wrapup_backend"):
            if functions[key]["calls"] != 1:
                raise RuntimeError(f"Expected a single {key} call")
        paragraph = profile["first_paragraph_ns"]
        control = functions["main_control"]
        # The longtable fixture consists of an alignment and can have no
        # outer vertical-mode paragraph. Keep its missing marker intact.
        if not (functions["lua_initialize"]["last_ns"] <= functions["load_fmt_file"]["first_ns"]
                <= functions["load_fmt_file"]["last_ns"] <= functions["main_control"]["first_ns"]
                <= profile["document_ns"] <= control["last_ns"]
                <= functions["wrapup_backend"]["first_ns"] and
                ((case == "table" and not paragraph) or
                 profile["document_ns"] <= paragraph <= control["last_ns"])):
            raise RuntimeError("Missing or unordered LaTeX phase boundaries")
        if case == "effects" and not functions["luatokencall"]["calls"]:
            raise RuntimeError("Missing direct Lua call")
    if enabled and passes[-1]["profile"]["functions"]["ship_out"]["calls"] != len(sample["pages"]):
        raise RuntimeError("Final pass page shipments differ from the PDF page count")


def check_default(launchers):
    source = (bench.CASES / "core.tex").read_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        # No user configuration should turn on timing in the default-off control.
        previous = bench.ENV.pop("NOVATEX_PROFILE", None)
        try:
            row = bench.compile_document(launchers["default"], source, Path(tmp))
            check_sample(row, False)
        finally:
            if previous is not None:
                bench.ENV["NOVATEX_PROFILE"] = previous


def summarize(rows):
    result = {mode: bench.summary([row[mode] for row in rows]) for mode in rows[0]}
    for a, b in (("off", "reference"), ("on", "off")):
        result[f"{a}_minus_{b}"] = measurements.paired_summary((r[a], r[b]) for r in rows)
    profiles = [[p["profile"] for p in row["on"]["processes"] if "profile" in p] for row in rows]

    def median_ms(values):
        return round(statistics.median(values) / 1e6, 3)

    times = {key: median_ms(sum(p["functions"][key]["self_ns"] for p in run) for run in profiles)
             for key in measurements.PROFILE_FUNCTIONS}
    result["median_self_ms"] = dict(sorted(times.items(), key=lambda x: -x[1]))
    result["median_preamble_ms"] = median_ms(
        sum(p["document_ns"] - p["functions"]["main_control"]["first_ns"] for p in run)
        for run in profiles)
    result["median_unattributed_ms"] = median_ms(
        sum(p["elapsed_ns"] - sum(f["self_ns"] for f in p["functions"].values()) for p in run)
        for run in profiles)
    return result


def measure(paths, fmt, case, runs, warmups, out):
    # The six orders balance first/middle/last positions and both directions.
    modes = ("reference", "off", "on")
    orders = list(itertools.permutations(modes))
    binaries = {key: paths[key] for key in modes}
    extra = ("bibtex", "kpsewhich") if case == "bibliography" else ()
    report = bench.report_header(binaries, 120, "instrumentation-overhead", extra)
    report["runner_sha256"][Path(__file__).name] = native.sha(Path(__file__))
    report["build"] = json.loads((Path(paths["reference"]).parents[1] / "build.json").read_text())
    report["instrumentation"] = json.loads((Path(paths["on"]).parents[1] / "profile.json").read_text())
    report.update(case=case, manifests={}, warmups=[], runs=[])
    initial = None
    for index in range(-warmups, runs):
        order = orders[index % len(orders)]
        print(case, index + 1, *order, flush=True)
        trial = bench.measure(case, {name: paths[name] for name in order}, 1, 0, 120)
        if trial["failures"]:
            raise RuntimeError(f"PDF mismatch in {case}: {trial['failures']}")
        report["manifests"].update(trial["manifests"])
        rows = {key: trial["results"][key]["samples"][0] for key in modes}
        if initial is None:
            initial = rows["reference"]
        for name, row in rows.items():
            check_sample(row, name == "on", case)
            if bench.differences(initial, row):
                raise RuntimeError("Output changed between repetitions")
            if index >= 0:
                check_twins.check_pair(rows["reference"], row, trial["manifests"], fmt, case)
        report["warmups" if index < 0 else "runs"].append({"order": order, "builds": rows})
    report["summary"] = summarize([r["builds"] for r in report["runs"]])
    bench.save_report(report, out / "timings.json")
    print(json.dumps(report["summary"], indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--profile", type=Path, default=native.ROOT / "out/profile")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", choices=bench.NAMES + bench.EXTENDED + list(bench.SEMANTICS))
    parser.add_argument("--runs", type=int, default=30)
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--suite-jobs", type=int, choices=(1, 2), default=1,
                        help="Concurrent correctness suites after serial twin checks")
    args = parser.parse_args()
    if args.case and args.suite_jobs != 1:
        parser.error("Keep timing trials serial")
    if args.runs < 1 or args.warmups < 0:
        parser.error("runs must be positive and warmups nonnegative")
    try:
        twins = args.twins.resolve()
        paths, fmt = engines(twins, args.profile.resolve())
        out = native.destination(args.output)
        if args.case:
            measure(paths, fmt, args.case, args.runs, args.warmups, out)
        else:
            check_default(paths)
            for mode in ("off", "on"):
                print("Checking", mode, flush=True)
                check_twins.check(twins, out / mode, candidate=paths[mode], suite_jobs=args.suite_jobs,
                                  check_sample=lambda row, candidate, case: check_sample(
                                      row, candidate and mode == "on", case))
        engines(twins, args.profile.resolve())
        outputs = (["timings.json"] if args.case else
                   ["off/verified.json", "on/verified.json"])
        bench.save_report({"profile_sha256": native.sha(args.profile / "profile.json"),
                           "output_sha256": {p: native.sha(out / p) for p in outputs}},
                          out / "checked.json")
    except (OSError, KeyError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"Profiling failed. {exc}")


if __name__ == "__main__":
    main()
