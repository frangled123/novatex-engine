#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Measure a native session at idle boundaries. Child peaks are reported separately."""

import argparse
from pathlib import Path

if __package__:
    from . import chapter_replay as chapters, check_chapters, live_rss
else:
    import chapter_replay as chapters
    import check_chapters
    import live_rss

bench, native, session = chapters.bench, chapters.native, chapters.session
require = chapters.require


def revisions(seed, count):
    for n in range(1, count + 1):
        key = ("amber.tex", "green.tex", "blue.tex")[(n - 1) % 3]
        yield f"reading-{n}", {**seed, key: f"Reading {n}. A clear sky.\n".encode()}


def inspect(report, count):
    rows = report["idle"]
    require(len(rows) == count + 1 and rows[0]["step"] == "ready", "Missing idle sample")
    for row, edit in zip(rows[1:], report["edits"], strict=True):
        require(edit["builds"]["session"]["decision"] == "hit" and edit["step"] == row["step"],
                "Missing live revision")
    peaks = {}
    for role in ("retained", "clean", "session"):
        first = report["seed"]["builds"][role]["peak_rss_kib"]
        edits = [e["builds"][role]["peak_rss_kib"] for e in report["edits"]]
        require(all(value and value > 0 for value in (first, *edits)), "Missing native peak")
        peaks[role] = dict(first=first, edits=edits)
    # A missing procfs sample must never look like a process using no memory.
    valid = all(r["status"] == "observed" and r["processes"] >= 2 for r in rows)
    return dict(process_peaks_kib=peaks, idle_complete=valid,
                idle_delta_kib=rows[-1]["rss_sum_kib"] - rows[0]["rss_sum_kib"] if valid else None)


def run(args):
    require(1 <= args.edits <= 100, "Choose one to one hundred edits")
    twins, variant = args.twins.resolve(), args.session.resolve()
    paths, build, engine = session.engines(twins, variant)
    out = native.destination(args.output)
    manager, compiler = session.build_manager(out)
    report = bench.report_header(paths, 120, "native-rss")
    report.update(checked=False, edits=[], idle=[], manifests={}, build=build, experiment=engine, manager=compiler)

    def sample(worker, step):
        state = live_rss.tree(worker.process.pid) if worker.process else dict(status="retired")
        report["idle"].append(dict(step=step, **state))
        print("Idle process tree", step, state["status"], state.get("processes"),
              "summed KiB", state.get("rss_sum_kib"), flush=True)

    try:
        seed = check_chapters.article({"amber.tex": b"Low tide.\n", "green.tex": b"Light fog.\n",
                                       "blue.tex": b"The wind dropped.\n"})
        chapters.exercise(out / "series", paths, manager, report, seed, revisions(seed, args.edits), memory=sample)
        report["memory"] = inspect(report, args.edits)
        require(session.engines(twins, variant)[1:] == (build, engine), "Engine changed")
        report["checked"] = True
        print("Native memory", report["memory"], flush=True)
    finally:
        bench.save_report(report, out / "memory.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--session", type=Path, default=native.ROOT / "out/session")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--edits", type=int, default=12)
    run(parser.parse_args())
