#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Check macro scanner traces, mutation, token indices and real diagnostic contexts."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

if __package__:
    from . import bench, bench_experiment, build_twins as native, check_twins
else:
    import bench
    import bench_experiment
    import build_twins as native
    import check_twins

FIXTURE = native.ROOT / "benchmarks/tokens"
EXPECTED = ["NVT9-A=([inner|reed])", "NVT9-B=east/inner", "NVT9-C=([east|stream])",
            "NVT9-D=([outer|!])", "NVT9-E=AAA", "NVT9-F=BBB"]


def expansion(log):
    start, end = "NVT9-OPEN\n", "NVT9-CLOSE\n"
    if log.count(start) != 1 or log.count(end) != 1 or log.index(start) > log.index(end):
        raise RuntimeError("Incomplete macro trace")
    body = log.split(start)[1].split(end)[0]
    if ([line for line in body.splitlines() if line.startswith("NVT9-")] != EXPECTED
            or not all(marker in body for marker in
                       [r"\labeltext #1->", r"\pair #1/#2", r"#1<-!", r"!->reed", r"\site ->B"])):
        raise RuntimeError("Unexpected expansion order or missing argument trace")
    return body


def context(log, source):
    anchor = br"\dispatch{2}"
    if source.count(anchor) != 1:
        raise ValueError("Expected one failing invocation")
    number = source.split(anchor)[0].count(b"\n") + 1
    first = f"./main.tex:{number}: Undefined control sequence."
    last = f"l.{number} " + anchor.decode()
    if log.count(first) != 1 or log.count(last) != 1:
        raise RuntimeError("Missing error or wrong source line")
    trace = log[log.index(first):log.index(last) + len(last)]
    if not all(event in trace for event in (r"\inspect #1->", r"\MissingSurveyCommand",
                                             r"\dispatch #1->", last)):
        raise RuntimeError("Lost nested expansion context")
    return trace


def check_error(out, launcher, mode, experiment="tokens"):
    source = (FIXTURE / "error.tex").read_bytes()
    folder = out / ("error-" + mode)
    folder.mkdir()
    (folder / "main.tex").write_bytes(source)
    command = launcher if isinstance(launcher, tuple) else (launcher,)
    result = subprocess.run([*command, "-interaction=nonstopmode", "-halt-on-error",
                             "-file-line-error", "-no-shell-escape", "--nosocket", "-recorder",
                             "main.tex"], cwd=folder, env=bench.ENV, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=120, text=True)
    if result.returncode != 1 or (folder / "main.pdf").exists():
        raise RuntimeError("Expected TeX failure before any PDF")
    if mode == "invalid" and f"NovaTeX {experiment} off: unknown setting" not in result.stderr:
        raise RuntimeError(f"Missing reason for disabled {experiment}")
    prefix = "NOVATEX_" + experiment.upper() + "_V1 "
    markers = [s for s in result.stderr.splitlines() if s.startswith(prefix)]
    bench_experiment.check_sample(experiment, {"passes": 1, "processes": [
        {"tool": "engine", "experiments": markers}]}, mode == "on")
    return {"context": context((folder / "main.log").read_text(), source), "exit": result.returncode,
            "source_sha256": bench.sha(source), "markers": markers}


def check_dispatch(out, report, paths, fmt):
    source = (FIXTURE / "dispatch.tex").read_bytes()
    report["guards"] = {}
    for mode, launcher in paths.items():
        folder = out / ("guards-" + mode)
        folder.mkdir()
        row = report["guards"][mode] = bench.compile_document(launcher, source, folder)
        bench_experiment.check_sample("dispatch", row, mode == "on")
        row["source_sha256"] = bench.sha(source)
        row["manifest_sha256"] = bench.measurements.register_inputs(folder, report["manifests"])
        row.update(bench.fingerprint(folder / "main.pdf", 120, include_words=True))
        text = " ".join(word for page in row["pages"] for word in page.pop("words"))
        if ("North Reed South Creek GULL Beach." not in text or
                (folder / "main.log").read_text().count("DISPATCH-LUA=GULL") != 1):
            raise RuntimeError("Lost alignment, Lua argument or deferred expansion")
        if mode == "reference":
            original = row
        else:
            check_twins.check_pair(original, row, report["manifests"], fmt, mode)
            if bench.differences(original, row):
                raise RuntimeError("Changed decoder control PDF")
    for process in report["guards"]["on"]["processes"]:
        counts = list(map(int, process["experiments"][0].split()[1:]))
        if not all(counts):
            raise RuntimeError("Expected both direct paths and all three scanner fallbacks")
        print("Decoder counts", *counts, flush=True)
    bench.ENV["NOVATEX_DISPATCH"] = "invalid"
    try:
        error = check_error(out, paths["default"], "invalid", "dispatch")
    finally:
        bench.ENV.pop("NOVATEX_DISPATCH")
    if error["context"] != report["traces"]["reference"]["error"]["context"]:
        raise RuntimeError("Unknown switch changed the diagnostic")
    report["invalid_setting"] = error


def check(out, report, paths, fmt, experiment="tokens"):
    source = (FIXTURE / "order.tex").read_bytes()
    original = None
    for mode, launcher in paths.items():
        print("Macro and error trace", mode, flush=True)
        folder = out / mode
        folder.mkdir()
        row = bench.compile_document(launcher, source, folder)
        report["traces"][mode] = row
        bench_experiment.check_sample(experiment, row, mode == "on")
        row["source_sha256"] = bench.sha(source)
        row["trace"] = expansion((folder / "main.log").read_text())
        row["manifest_sha256"] = bench.measurements.register_inputs(folder, report["manifests"])
        evidence = []
        row.update(bench.fingerprint(folder / "main.pdf", 120, include_words=True, evidence=evidence))
        text = " ".join(row["pages"][0].pop("words"))
        if "first later later." not in text or "current site is B." not in text:
            raise RuntimeError("Lost binding after macro redefinition")
        row["error"] = check_error(out, launcher, mode, experiment)
        if mode == "reference":
            original, before = row, evidence
        else:
            if row["trace"] != original["trace"] or row["error"]["context"] != original["error"]["context"]:
                raise RuntimeError(f"Macro or diagnostic trace mismatch in {mode}")
            row["differences"] = bench.compare(original, row, before, evidence, row)
            if row["differences"]:
                raise RuntimeError("Token control PDF changed")
            check_twins.check_pair(original, row, report["manifests"], fmt, mode)
    if experiment == "dispatch":
        check_dispatch(out, report, paths, fmt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--experiment", choices=("tokens", "dispatch"), default="tokens")
    parser.add_argument("--build", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    name = args.experiment
    bench.ENV.pop("NOVATEX_" + name.upper(), None)
    try:
        twins = args.twins.resolve()
        root = (args.build or native.ROOT / "out" / name).resolve()
        paths, fmt = bench_experiment.engines(twins, root, name)
        out = native.destination(args.output)
        report = bench.report_header(paths, 120, "token-traces")
        report.update(build=json.loads((twins / "build.json").read_text()),
                      experiment=json.loads((root / (name + ".json")).read_text()),
                      traces={}, manifests={}, checked=False)
        for script in (__file__, bench_experiment.__file__):
            report["runner_sha256"][Path(script).name] = native.sha(Path(script))
        try:
            check(out, report, paths, fmt, name)
            bench_experiment.engines(twins, root, name)
            report["checked"] = True
        finally:
            bench.save_report(report, out / (name + ".json"))
        print("Macro expansion and error contexts agree")
    except (OSError, KeyError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"Token check failed. {exc}")


if __name__ == "__main__":
    main()
