#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Trusted four-file projects. Compare every revision before committing its PDF."""

import argparse
import json
from pathlib import Path
import re
import sys
import time

if __package__:
    from . import bench, bench_edits, bench_session as replay, build_twins as native, publication, session
else:
    import bench
    import bench_edits
    import bench_session as replay
    import build_twins as native
    import publication
    import session

FIXTURE = native.ROOT / "benchmarks/field"
PROFILES = {"cjk": "潮位上涨，南岸有风。", "plot": "The marker leans towards the water."}


def original(profile):
    return {name + ".tex": (FIXTURE / (file + ".tex")).read_bytes() for name, file in (
        ("main", profile), ("body", profile + "-body"), ("station", "station"), ("data", "data"))}


def revisions(profile, warmups, runs):
    seed = original(profile)
    body = seed["body.tex"].decode()
    changed = re.sub(r"Field note: .*", "Field note: " + PROFILES[profile], body, count=1)
    edit = {**seed, "body.tex": changed.encode()}
    yield "control", "body", edit, None
    yield "control", "external", {**edit, "data.tex": seed["data.tex"].replace(b"47", b"52")}, None
    yield "control", "undo", seed, None
    previous = seed
    for i in range(-warmups, runs):
        value = str(100 + (i % 700)).encode()
        previous = {**seed, "data.tex": seed["data.tex"].replace(b"47", value)}
        yield "warmups" if i < 0 else "runs", "reading", previous, None
    yield "control", "dependency", {
        **previous, "station.tex": seed["station.tex"].replace(b"Marsh Gate", b"Reed Point")}, "station-changed"


def validate(pages, aux, sources):
    replay.check_content(pages, aux, sources)
    first = "".join(pages[0]["words"])
    place = sources["station.tex"].decode().split("{")[-1].split("}")[0]
    value = re.search(rb"showed (\d+) centimetres", sources["data.tex"])[1].decode()
    note = sources["body.tex"].decode().split("Field note: ")[1].splitlines()[0]
    required = [place, "showed " + value + " centimetres", note]
    if b"ctexart" in sources["main.tex"]:
        required.extend(("清晨", "∇", "𝛁"))
    else:
        required.extend(("height", "high water", "hours"))
    for item in required:
        if item.replace(" ", "") not in first:
            raise RuntimeError(f"Missing field observation {item}")


def inspect(folder, row, sources, report, evidence, name):
    replay.inspect(folder, row, sources, report, evidence.setdefault(name, []), validate=validate)
    manifest = report["manifests"][row["manifest_sha256"]]
    check_sources(sources, manifest)
    row["status"] = "verified"


def check_sources(sources, manifest):
    observed = [(f["name"], f["sha256"]) for f in manifest["files"] if f["scope"] == "project"]
    if sorted(observed) != sorted(bench_edits.identify(sources)["source_sha256"].items()):
        raise RuntimeError("Missing, extra or stale field input")


def totals(report):
    """Include the initial document, preparation, control edits, warmups and fallback once."""
    entries = [report["cold"], *report["control"], *report["warmups"], *report["runs"]]
    result = {}
    for role in ("retained", "session"):
        builds = [e["builds"][role] for e in entries]
        setup = report["startup"]["ms"] if role == "session" else 0
        result[role] = dict(ms=round(setup + sum(row["ms"] for row in builds), 3),
                            revisions=len(builds), passes=sum(row["passes"] for row in builds))
    return result


def trace(root, report, profile, manager, paths, warmups, runs):
    root.mkdir()
    sources = original(profile)
    retained, task = root / "retained", root / "worker"
    pub = publication.Publication(root / "verified")
    seed = report["cold"] = dict(bench_edits.identify(sources), builds={}, order=["retained", "session"])
    evidence = {}
    for name, folder in (("retained", retained), ("session", task)):
        row = seed["builds"][name] = {}
        replay.full(paths, folder, row, sources, cold=True, candidate=name == "session")
        inspect(folder, row, sources, report, evidence, name)
    replay.compare(seed, report, evidence, "retained", ["session"])
    print("Field first", profile, [(x["passes"], x["ms"], x["peak_rss_kib"])
                                   for x in seed["builds"].values()], flush=True)
    worker = session.Session(manager, paths["candidate"], task, project=profile, field=profile)
    previous = seed
    try:
        start = time.perf_counter_ns()
        try:
            report["startup"] = worker.start()
        except session.Declined as exc:
            report["startup"] = {"reason": str(exc), "ms": session.elapsed(start)}
            worker.close()
        print("Field setup", profile, report["startup"], flush=True)
        for i, (phase, step, sources, expected) in enumerate(revisions(profile, warmups, runs)):
            request = pub.begin(sources)
            order = replay.ORDERS[len(report[phase]) % len(replay.ORDERS)]
            entry = dict(bench_edits.identify(sources), previous=previous["revision"], step=step,
                         order=order, builds={})
            entry["changed_files"] = [key for key, sha in entry["source_sha256"].items()
                                      if previous["source_sha256"][key] != sha]
            report[phase].append(entry)
            evidence = {}
            for name in order:
                row = entry["builds"][name] = {}
                if name == "session":
                    folder = replay.attempt(worker, paths, root / f"fallback-{i}", row,
                                            sources, project=profile)
                    candidate = folder
                else:
                    folder = retained if name == "retained" else root / f"clean-{i}"
                    before = bench.auxiliary_state(folder) if name == "retained" else {}
                    if name == "retained" and before != previous["builds"]["retained"]["aux"]:
                        raise RuntimeError("Retained auxiliary state changed")
                    replay.full(paths, folder, row, sources, cold=name == "clean")
                    row["aux_before"] = before
                inspect(folder, row, sources, report, evidence, name)
            replay.compare(entry, report, evidence, "clean", ("session", "retained"))
            rows = entry["builds"]
            if (entry["revision"] == previous["revision"] or
                    rows["clean"]["pages"] == previous["builds"]["retained"]["pages"]):
                raise RuntimeError("Edit had no visible effect")
            result = rows["session"]
            print("Field", profile, phase, step, result["decision"], result.get("reason", ""),
                  [rows[role]["ms"] for role in replay.ORDERS[0]], flush=True)
            if result.get("reason") != expected or result["decision"] != ("fallback" if expected else "hit"):
                raise RuntimeError("Unexpected field decision")
            if step == "external":
                # Same inputs, different submission. A stale result may not replace the last PDF.
                old = pub.pdf.read_bytes()
                current = pub.begin(sources)
                try:
                    pub.commit(request, entry, candidate)
                except publication.Refused as exc:
                    if str(exc) != "superseded" or pub.pdf.read_bytes() != old:
                        raise
                else:
                    raise RuntimeError("Superseded revision was published")
                request = current
            pub.commit(request, entry, candidate)
            if native.sha(pub.pdf) != result["pdf_sha256"]:
                raise RuntimeError("Wrong verified PDF")
            previous = entry
    finally:
        worker.close()
    report["summary"] = replay.summarize(report["runs"])
    report["controls"] = replay.summarize(report["control"])
    report["sequence"] = totals(report)
    print("Field sequence", profile, report["sequence"], flush=True)
    print("Field controls", profile, report["controls"]["hits"], "hits",
          report["controls"]["fallbacks"], "full fallbacks", flush=True)
    if report["runs"]:
        print("Field summary", profile, json.dumps(report["summary"]), flush=True)


def run(args):
    paths, baseline, record = session.engines(args.twins.resolve(), args.session.resolve())
    bench.ENV.pop("NOVATEX_SESSION", None)
    out = native.destination(args.output)
    manager, compiler = session.build_manager(out)
    for profile in PROFILES:
        report = bench.report_header(paths, 120, "field-" + profile)
        report.update(build=baseline, experiment=record, manager=compiler, manifests={},
                      control=[], warmups=[], runs=[], checked=False)
        for name in (__file__, session.__file__, replay.__file__, bench_edits.__file__, publication.__file__):
            report["runner_sha256"][Path(name).name] = native.sha(Path(name))
        try:
            trace(out / profile, report, profile, manager, paths, args.warmups, args.runs)
            session.engines(args.twins.resolve(), args.session.resolve())
            report["checked"] = True
        finally:
            bench.save_report(report, out / (profile + ".json"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--session", type=Path, default=native.ROOT / "out/session")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=0)
    parser.add_argument("--warmups", type=int, default=0)
    args = parser.parse_args()
    if sys.platform != "linux" or min(args.runs, args.warmups) < 0 or args.warmups and not args.runs:
        parser.error("Requires Linux and nonnegative counts with warmups only for repeated edits")
    run(args)
