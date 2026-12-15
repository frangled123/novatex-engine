#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Whole project checks with time attribution or an isolated reversible change."""

import argparse
import json
from pathlib import Path

if __package__:
    from . import chapter_replay as c, check_mixing, profile_engine, bench_experiment, check_nodes, check_tokens
else:
    import chapter_replay as c
    import check_mixing
    import profile_engine
    import bench_experiment
    import check_nodes
    import check_tokens

CASES = ("course", "survey", "micro", "drawing", "long")


def sources(case):
    if case == "course":
        return check_mixing.sources("course", "first")
    fixture = dict(survey="tokens", micro="tokens", drawing="cases", long="workloads")[case]
    return {"main.tex": (c.native.ROOT / "benchmarks" / fixture / (case + ".tex")).read_bytes()}


def sample(path, folder, case, row, report):
    files = sources(case)
    if case == "course":
        check_mixing.build(path, folder, files, {}, "course", "first", row, report)
    else:
        c.replay.full({"reference": path}, folder, row, files, cold=True)
        c.sample(folder, files, row, report, [])


def run(args):
    twins, variant = args.twins.resolve(), args.variant.resolve()
    name = "readahead" if args.readahead else "profile"
    c.bench.ENV.pop("NOVATEX_" + name.upper(), None)

    def installed():
        if args.readahead:
            return bench_experiment.engines(twins, variant, name)
        return profile_engine.engines(twins, variant)

    paths, fmt = installed()
    out = c.native.destination(args.output)
    report = c.bench.report_header(paths, 120, "projects")
    report.update(checked=False, manifests={}, cases={}, build=json.loads((twins / "build.json").read_text()),
                  variant=json.loads((variant / (name + ".json")).read_text()))
    report["runner_sha256"][Path(__file__).name] = c.native.sha(Path(__file__))
    try:
        if args.readahead:
            for label, checker in (("macros", check_tokens.check), ("nodes", check_nodes.check)):
                (out / label).mkdir()
                report[label] = dict(traces={}, manifests={})
                checker(out / label, report[label], paths, fmt, name)
                print("Verified format control", label, flush=True)
        for case in CASES:
            record = report["cases"][case] = dict(samples=[], **c.edits.identify(sources(case)))
            for i in range(args.runs):
                trial = {}
                record["samples"].append(trial)
                for role in bench_experiment.ORDERS[i % 6]:
                    row = trial[role] = {}
                    sample(paths[role], out / f"{case}-{i}-{role}", case, row, report)
                    if args.readahead:
                        bench_experiment.check_sample(name, row, role == "on", case)
                    else:
                        profile_engine.check_sample(row, role == "on", case)
                ref = trial["reference"]
                for key in ("off", "on"):
                    candidate = trial[key]
                    c.check_twins.check_pair(ref, candidate, report["manifests"], fmt, case)
                    c.require(not c.bench.differences(ref, candidate) and
                              all(ref.get(k) == candidate.get(k) for k in ("cards_sha256", "glyphs", "passes")),
                              f"Changed {case} {key}")
            if args.readahead:
                stats = record["stats"] = bench_experiment.summarize(record["samples"])
                print("Verified format reads", case, len(ref["pages"]), ref["passes"],
                      trial["on"]["processes"][0]["experiments"], stats["reference_over_on"], flush=True)
            else:
                stats = record["stats"] = profile_engine.summarize(record["samples"])
                print("Profiles", case, len(ref["pages"]), ref["passes"], stats["median_self_ms"],
                      stats["median_unattributed_ms"], flush=True)
        c.require(installed() == (paths, fmt), "Changed variant during run")
        report["checked"] = True
    finally:
        c.bench.save_report(report, out / "projects.json")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--twins", type=Path, required=True)
    cli.add_argument("--variant", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--runs", type=int, default=1)
    cli.add_argument("--readahead", action="store_true", help="Check the separate read-ahead build")
    args = cli.parse_args()
    if args.runs < 1:
        cli.error("Positive repetition count required")
    run(args)
