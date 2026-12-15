#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Check a standalone engine experiment or time balanced, source-only project builds."""

import argparse
import itertools
import json
from pathlib import Path
import random
import statistics
import subprocess
import sys

if __package__:
    from . import bench, build_experiment, build_twins as native, check_twins, profile_engine
else:
    import bench
    import build_experiment
    import build_twins as native
    import check_twins
    import profile_engine


MODES = ("reference", "off", "on")
ORDERS = list(itertools.permutations(MODES))
FIXTURES = {name: native.ROOT / "benchmarks/tokens" / (name + ".tex")
            for name in ("micro", "survey")}


def engines(twins, root, name):
    spec = build_experiment.EXPERIMENTS[name]
    return profile_engine.engines(twins, root, name=name, diff=spec["diff"], files=spec["files"])


def check_sample(name, row, enabled, case=None):
    processes = [p for p in row["processes"] if p["tool"] != "bibtex"]
    if len(processes) != row["passes"] or not processes:
        raise RuntimeError("Incomplete pass record")
    for process in processes:
        records = process.get("experiments", [])
        if len(records) != int(enabled) or "profile" in process:
            raise RuntimeError("Missing or unsolicited experiment marker")
        if not enabled:
            continue
        marker, *values = records[0].split()
        expected = {"format": 3, "tokens": 4, "nodes": 7, "dispatch": 5,
                    "readahead": 5, "argument": 2, "slots": 2}[name]
        if (marker != "NOVATEX_" + name.upper() + "_V1" or len(values) != expected
                or not all(v.isascii() and v.isdigit() for v in values)):
            raise RuntimeError("Invalid experiment marker")
        counts = [int(v) for v in values]
        if name == "slots" and (not counts[0] or counts[1]):
            raise RuntimeError("No protected function calls or unexpected Lua errors")
        if name == "argument" and not all(counts):
            raise RuntimeError("Missing undelimited argument or general scanner activity")
        if name == "format" and not all(counts):
            raise RuntimeError("Did not exercise both widths and the original fallback")
        if name == "readahead":
            requests, fills, direct, copied, bypassed = counts
            if (not all(counts) or fills + direct >= requests
                    or copied > fills * 32768 or bypassed < direct * 32768):
                raise RuntimeError("Invalid format read or byte counts")
        if name == "tokens" and not all(counts[:3]):
            raise RuntimeError("Missing token span reuse, recording or linked traversal")
        if name == "dispatch" and not (counts[0] and counts[1] and counts[3]):
            raise RuntimeError("Missing character, control sequence or scanner fallback")
        if name == "nodes" and (case != "table" or any(counts)):
            paragraphs, scans, copied, served, linked, invalid, ns = counts
            if (not 0 < paragraphs <= scans <= copied <= 256 * scans
                    or not 0 < served <= copied or invalid > min(scans, linked) or not ns):
                raise RuntimeError("Invalid paragraph scan, copy, fallback or clock counters")


def ratio(pairs):
    if len(pairs) < 30:
        return None
    values = [x["ms"] / y["ms"] for x, y in pairs]
    rng = random.Random(1)
    medians = sorted(statistics.median(rng.choices(values, k=len(values))) for _ in range(10000))
    return {"median": round(statistics.median(values), 4),
            "ci95": [round(medians[i], 4) for i in (249, 9749)]}


def summarize(rows):
    result = {mode: bench.summary([r[mode] for r in rows]) for mode in MODES}
    for a, b in (("reference", "on"), ("off", "on"), ("reference", "off")):
        pairs = [(r[a], r[b]) for r in rows]
        result[f"{a}_minus_{b}"] = bench.measurements.paired_summary(pairs)
        result[f"{a}_over_{b}"] = ratio(pairs)
    return result


def measure(report, name, paths, fmt, case, runs, warmups):
    initial = None
    for i in range(-warmups, runs):
        order = ORDERS[i % len(ORDERS)]
        print(case, i + 1, *order, flush=True)
        trial = bench.measure(case, {mode: paths[mode] for mode in order}, 1, 0, report["dpi"],
                              fixture=FIXTURES.get(case))
        rows = {mode: trial["results"][mode]["samples"][0] for mode in MODES}
        entry = {"order": order, "builds": rows, "differences": trial["failures"]}
        report["warmups" if i < 0 else "runs"].append(entry)
        report["manifests"].update(trial["manifests"])
        if trial["failures"]:
            raise RuntimeError(f"Output mismatch {trial['failures']}")
        if initial is None:
            initial = rows["reference"]
            report["source_sha256"] = trial["source_sha256"]
        if report["source_sha256"] != trial["source_sha256"]:
            raise RuntimeError("Source changed during measurement")
        for mode, row in rows.items():
            check_sample(name, row, mode == "on", case)
            if bench.differences(initial, row):
                raise RuntimeError(f"Output changed between repetitions for {mode}")
            check_twins.check_pair(rows["reference"], row, report["manifests"], fmt, case)
    report["summary"] = summarize([r["builds"] for r in report["runs"]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("experiment", choices=build_experiment.EXPERIMENTS)
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--build", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", choices=bench.NAMES + list(bench.SEMANTICS) + list(FIXTURES))
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--warmups", type=int, default=0)
    parser.add_argument("--suite-jobs", type=int, choices=(1, 2), default=1,
                        help="Concurrent correctness suites after serial twin checks")
    args = parser.parse_args()
    if args.case and args.suite_jobs != 1:
        parser.error("Keep timing trials serial")
    if args.runs < 1 or args.warmups < 0 or (not args.case and (args.runs != 1 or args.warmups)):
        parser.error("Use a named case for repetitions, with positive runs and nonnegative warmups")
    try:
        name = args.experiment
        bench.ENV.pop(build_experiment.EXPERIMENTS[name]["switch"], None)
        twins = args.twins.resolve()
        root = (args.build or native.ROOT / "out" / name).resolve()
        paths, fmt = engines(twins, root, name)
        out = native.destination(args.output)
        if not args.case:
            check_twins.check(twins, out / "on", candidate=paths["on"], suite_jobs=args.suite_jobs,
                              check_sample=lambda row, enabled, case: check_sample(name, row, enabled, case))
            engines(twins, root, name)
            return
        report = bench.report_header(paths, 120, name)
        report["runner_sha256"][Path(__file__).name] = native.sha(Path(__file__))
        report.update(build=json.loads((twins / "build.json").read_text()),
                      experiment=json.loads((root / (name + ".json")).read_text()),
                      case=args.case, warmups=[], runs=[], manifests={}, checked=False)
        try:
            measure(report, name, paths, fmt, args.case, args.runs, args.warmups)
            engines(twins, root, name)
            report["checked"] = True
        finally:
            bench.save_report(report, out / "timings.json")
        print(json.dumps(report["summary"], indent=2))
    except (OSError, KeyError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"Experiment failed. {exc}")


if __name__ == "__main__":
    main()
