#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Check same-project Linux replay against unmodified retained and clean builds."""

import argparse
import itertools
import json
from pathlib import Path
import random
import statistics
import subprocess
import sys
import time
import unicodedata

if __package__:
    from . import bench, bench_edits, build_twins as native, check_twins, session
else:
    import bench
    import bench_edits
    import build_twins as native
    import check_twins
    import session

CHANGES = {
    "first": ("body.tex", b"seven sandpipers", b"nine sandpipers"),
    "heading": ("body.tex", b"Morning at", b"Afternoon at"),
    "last": ("body.tex", b"five herons", b"eight herons"),
    "preamble": ("main.tex", b"Otter Bend", b"Otter Creek"),
}
ORDERS = list(itertools.permutations(("retained", "clean", "session")))


def original():
    return {p: (session.FIXTURE / p).read_bytes() for p in ("main.tex", "body.tex")}


def edit(sources, step):
    if step == "unchanged":
        return sources
    name, a, b = CHANGES[step]
    data = sources[name]
    if data.count(a) + data.count(b) != 1:
        raise ValueError("Ambiguous fixture edit")
    return {**sources, name: data.replace(a, b) if a in data else data.replace(b, a)}


def stage(folder, sources):
    folder.mkdir(exist_ok=True)
    for name, data in sources.items():
        path = folder / name
        if not path.exists() or path.read_bytes() != data:
            path.write_bytes(data)


def check_content(pages, aux, sources):
    if len(pages) != 2 or aux.count(br"\newlabel{ledger}{{1}{2}") != 1:
        raise RuntimeError("Expected the ledger label on page two")
    first, last = [unicodedata.normalize("NFKC", " ".join(p["words"])) for p in pages]
    for key, text in (("first", first), ("heading", first), ("last", last),
                      ("preamble", first), ("preamble", last)):
        name, a, b = CHANGES[key]
        wanted, stale = (a, b) if a in sources[name] else (b, a)
        if wanted.decode() not in text or stale.decode() in text:
            raise RuntimeError(f"Missing or stale {key} revision")
    if "ledger is on page 2." not in first or "Evening ledger" not in last:
        raise RuntimeError("Missing printed forward reference or target")


def inspect(folder, row, sources, report, evidence, *, validate=check_content):
    if any((folder / key).read_bytes() != data for key, data in sources.items()):
        raise RuntimeError("Edited source changed during build")
    row["manifest_sha256"] = bench.measurements.register_inputs(folder, report["manifests"])
    row.update(bench.fingerprint(folder / "main.pdf", report["dpi"],
                                 include_words=True, evidence=evidence))
    validate(row["pages"], (folder / "main.aux").read_bytes(), sources)
    for page in row["pages"]:
        del page["words"]


def compare(entry, report, evidence, expected, keys):
    rows = entry["builds"]
    failures = entry["differences"] = {}
    for key in keys:
        differences = bench.compare(rows[expected], rows[key], evidence[expected], evidence[key], entry)
        if differences:
            failures[key] = differences
        check_twins.check_pair(rows[expected], rows[key], report["manifests"],
                               report["build"]["format_sha256"], key)
    if failures:
        raise RuntimeError(f"Complete PDF mismatch {failures}")


def full(paths, folder, row, sources, *, cold=False, candidate=False):
    stage(folder, sources)
    previous = None if cold else bench.auxiliary_state(folder)
    bench.compile_project(paths["candidate" if candidate else "reference"], folder, row, previous)


def attempt(worker, paths, dest, row, sources, *, project=None):
    if project == worker.project and not worker.inflight:
        stage(worker.folder, sources)
    start = time.perf_counter_ns()
    try:
        if project != worker.project:
            raise session.Declined("project-changed")
        if worker.inflight:
            raise session.Declined("busy")
        row.update(worker.replay(), decision="hit")
        return worker.folder
    except session.Declined as exc:
        worker.close()
        row.update(decision="fallback", reason=str(exc), attempt_ms=session.elapsed(start))
        try:
            full(paths, dest, row, sources, cold=True)
        finally:
            row.update(full_ms=row.get("ms"), ms=session.elapsed(start))
        return dest


def summarize(runs):
    hits = [r["builds"] for r in runs if r["builds"]["session"]["decision"] == "hit"]
    misses = [r["builds"] for r in runs if r["builds"]["session"]["decision"] == "fallback"]
    result = {"hits": len(hits), "fallbacks": len(misses), "steps": {}}
    if misses:
        result["fallback"] = bench.summary([row["session"] for row in misses])
    for step in dict.fromkeys(run["step"] for run in runs):
        rows = [run["builds"] for run in runs if run["step"] == step
                and run["builds"]["session"]["decision"] == "hit"]
        if not rows:
            continue
        summary = {mode: bench.summary([row[mode] for row in rows]) for mode in ORDERS[0]}
        summary["retained_minus_session"] = bench.measurements.paired_summary(
            (row["retained"], row["session"]) for row in rows)
        if len(rows) >= 30:
            ratios = [row["retained"]["ms"] / row["session"]["ms"] for row in rows]
            rng = random.Random(1)
            draws = sorted(statistics.median(rng.choices(ratios, k=len(rows))) for _ in range(10000))
            summary["paired_retained_over_session"] = {
                "median": round(statistics.median(ratios), 4),
                "ci95": [round(draws[i], 4) for i in (249, 9749)]}
        result["steps"][step] = summary
    return result


def trace(out, report, manager, paths, only, runs, warmups):
    sources = original()
    retained, task = out / "retained", out / "worker"
    seed = report["cold"] = dict(bench_edits.identify(sources), builds={}, order=["retained", "session"])
    evidence = {}
    for mode, folder in (("retained", retained), ("session", task)):
        row = seed["builds"][mode] = {}
        full(paths, folder, row, sources, cold=True, candidate=mode == "session")
        inspect(folder, row, sources, report, evidence.setdefault(mode, []))
    compare(seed, report, evidence, "retained", ["session"])
    del evidence
    worker = session.Session(manager, paths["candidate"], task)
    if only:
        steps = [(number, only) for number in range(-warmups, runs)]
    else:
        steps = list(enumerate(("unchanged", *CHANGES)))
    try:
        start = time.perf_counter_ns()
        try:
            report["startup"] = worker.start()
        except session.Declined as exc:
            worker.close()
            report["startup"] = {"reason": str(exc), "ms": session.elapsed(start)}
        for index, (number, step) in enumerate(steps):
            previous = bench_edits.identify(sources)["revision"]
            sources = edit(sources, step)
            order = ORDERS[number % len(ORDERS)]
            print(index, step, *order, flush=True)
            entry = dict(bench_edits.identify(sources), previous=previous, step=step,
                         order=order, builds={})
            report["warmups" if number < 0 else "runs"].append(entry)
            evidence = {}
            for mode in order:
                row = entry["builds"][mode] = {}
                if mode == "session":
                    folder = attempt(worker, paths, out / f"fallback-{index}", row, sources)
                else:
                    folder = retained if mode == "retained" else out / f"clean-{index}"
                    full(paths, folder, row, sources, cold=mode == "clean")
                inspect(folder, row, sources, report, evidence.setdefault(mode, []))
            compare(entry, report, evidence, "clean", ["session", "retained"])
            current = entry["builds"]["session"]
            print(current["decision"], current.get("reason", ""), current["ms"], "ms", flush=True)
    finally:
        worker.close()
    report["summary"] = summarize(report["runs"])
    for entry in report["warmups"] + report["runs"]:
        result = entry["builds"]["session"]
        expected = "prefix-changed" if entry["step"] == "preamble" else None
        if result.get("reason") != expected:
            raise RuntimeError(f"Unexpected session decision for {entry['step']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--session", type=Path, default=native.ROOT / "out/session")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--only", choices=("last",))
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--warmups", type=int, default=0)
    args = parser.parse_args()
    if sys.platform != "linux" or args.runs < 1 or args.warmups < 0:
        parser.error("Requires Linux, positive runs and nonnegative warmups")
    if not args.only and (args.runs != 1 or args.warmups):
        parser.error("Use --only last for a repeated edit")
    bench.ENV.pop("NOVATEX_SESSION", None)
    try:
        twins, variant = args.twins.resolve(), args.session.resolve()
        paths, baseline, record = session.engines(twins, variant)
        out = native.destination(args.output)
        manager, compiler = session.build_manager(out)
        report = bench.report_header(paths, 120, "session")
        report.update(build=baseline, experiment=record, manager=compiler, manifests={},
                      warmups=[], runs=[], checked=False)
        for name in (__file__, session.__file__, bench_edits.__file__):
            report["runner_sha256"][Path(name).name] = native.sha(Path(name))
        try:
            trace(out, report, manager, paths, args.only, args.runs, args.warmups)
            session.engines(twins, variant)
            report["checked"] = True
        finally:
            bench.save_report(report, out / "session.json")
        print(json.dumps(report["summary"], indent=2))
    except (OSError, KeyError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"Session check failed. {exc}")


if __name__ == "__main__":
    main()
