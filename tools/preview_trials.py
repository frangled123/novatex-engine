#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Separate window validation cost from engine changes on the #102 panels."""
import argparse
import json
from pathlib import Path
import sys

if __package__:
    from . import preview_engine, kernel_trials as study, kernel_results, holdouts29 as held
else:
    import preview_engine
    import kernel_trials as study
    import kernel_results
    import holdouts29 as held

SOURCES = {
    "dependencies.py": "0b80060bf52d0550869d1509c08b93a57c8273fd4229c1f5fec6973a58ccbed4",
    "preview_engine.py": "4bde2a59080820034aff8bc39c6f8b36af4be166c7bb7134136bcf8a6229e081",
}
DIRECT = {k: v for k, v in study.DIRECT.items() if k not in ("withdraw", "pool")}
SETS = study.bench.SETS
POLICIES = study.bench.POLICY + study.POLICIES
PINS = {
    "empty": "5fd04590ace98cfc507f621bbf27cf0398f9fbef2806b01f881bc77a01d1c523",
    "held": "826cf1608a48dea4670b63b574d0bc01eebdf814aaf32f5e047e9712f564668e",
    "main": "bd942d5afa80eb8ae25397bfb988c9c37b888f3dfaf2edc2baa8d0cd20fb51b7",
    "repeat": "195b1f1a591fb5a2fe70add631361a62847849214615c21076cb46df67f800d8",
}
AUDIT = "3a9038e51b72103afe06c87605981195a06319ef9ec14b9e7cf7a9389c9851f3"


def compact(root):
    f = study.f
    result = f.gather(sorted(root.glob("proof*/proof.json")))
    raw = f.check.read(root/"independent/history.json")
    study.need(raw["complete"] is True and all(raw[k] == result[k] for k in ("binary", "trees", "format")),
               "Other engines or distribution")
    report = dict(result, independent={k: f.reduce_case(c) for k, c in raw["cases"].items()})
    validate(report)
    return report


def validate(report):
    f = study.f
    f.validate(report, window=preview_engine.WINDOW)
    stock = held.source.read(held.BASE/"stock.json", held.STOCK)
    edits = held.source.read(held.BASE/"edits.json", held.EDITS)
    added = report["independent"]
    study.need(list(added) == list(edits) == [k for k, s in stock.items() if s[0]]
               and not added.keys() & report["cases"].keys(), "Changed holdout membership")
    for i, (key, c) in enumerate(added.items()):
        rows = [[a[2], len(control[1][2]), control[1][4], a[1]]
                for a, control in zip(c["audit"], c["controls"])]
        study.need(len(rows) == 4 and rows[0] == stock[key] and
                   all(len({r[j] for r in rows}) == 4 for j in (2, 3)), "Lost or invisible edits")
        revisions = [["first" if not j else "revision-"+str(j), r[3], r[0]] for j, r in enumerate(rows)]
        f.validate_case(key, c, (i, "independent29", None, revisions, rows), window=preview_engine.WINDOW)
    data = {}
    for group in ("cases", "independent"):
        subjects = report[group].values()
        stats = [s["validation"] for c in subjects for seq in c["launches"] for s in seq]
        window = sum(r.get("window_bytes", 0) for r in stats)
        study.need(window > 0, "Window accounting")
        data[group] = dict(f.tallies(subjects), window_bytes=window,
                           compared_bytes=sum(r["compared_bytes"] for r in stats),
                           compare_ns=sum(r["compare_ns"] for r in stats))
    return data


def audit():
    p = argparse.ArgumentParser()
    p.add_argument("path", type=Path)
    p.add_argument("--source", type=Path, help="export the original shards to a new file")
    args = p.parse_args()
    if args.source:
        report = compact(args.source)
        with args.path.open("x") as output:
            json.dump(report, output, separators=(",", ":"))
            output.write("\n")
        report = study.f.check.read(args.path)
    else:
        report = held.source.read(args.path, AUDIT)
    print(json.dumps(validate(report)))


def verify(twins, directory):
    for name, digest in SOURCES.items():
        study.need(study.build.native.sha(Path(__file__).with_name(name)) == digest, "Changed input monitor")
    return preview_engine.verify(twins, directory)


if __name__ == "__main__":
    cfg = dict(direct=DIRECT, sets=SETS, binary=preview_engine.BINARY, policies=POLICIES,
               profile=sys.modules[__name__])
    if sys.argv[1:2] == ["audit"]:
        sys.argv.pop(1)
        audit()
    elif sys.argv[1:2] == ["review"]:
        sys.argv.pop(1)
        kernel_results.main(PINS, new=None, comparisons=(study.bench.POLICY,
                            *zip(study.bench.POLICY, study.POLICIES)), **cfg)
    else:
        study.execute(study.arguments(SETS).parse_args(), session=preview_engine.Candidate, **cfg)
