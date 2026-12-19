#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Use the established three-way oracle; keep actual per-pass decisions separate."""
import json
import os
from pathlib import Path

if __package__:
    from . import adaptive24, build_native24 as build, verify_coverage as prior
else:
    import adaptive24
    import build_native24 as build
    import verify_coverage as prior

need, v = build.need, build.boot.v


def check(sample):
    reused = bool(sample["resume"])
    need((not reused or sample["candidate"]) and
         sample["layout"] == (("inherited" if reused else "fresh") if sample["candidate"] else "off")
         and ("init" in sample) == (sample["layout"] == "fresh")
         and ("dispatch" in sample) == sample["candidate"], "Detached native path")
    if sample["choice"] == "full":
        need(sample.get("reason") == "previous-denial" and sample["cause"] and not reused
             and not sample.get("saved"), "Misclassified adaptation")
    return {k: sample[k] for k in ("choice", "select_ns", "cause", "stop", "layout", "init", "dispatch",
            "retired", "guard", "events", "validation", "ns", "rss", "order") if k in sample}


def audit(args, versions):
    directory = args.checkpoint.resolve()
    info = build.verify(args.twins.resolve(), directory)
    need(info["audit"] and 0 <= args.shard < args.count, "Invalid run")
    out = build.native.destination(args.output)
    record = dict(binary=info["binary"], cases={}, complete=False)

    def save():
        path = out/"pending.json"
        path.write_text(json.dumps(record, separators=(",", ":")))
        os.replace(path, out/"proof.json")

    with v.lab.lab(args, out) as (work, setup, trees):
        record.update(trees=trees.indexes, format=setup["format"])
        for i, (name, group, entry, _, history) in enumerate(versions(args)):
            if i % args.count != args.shard or args.only and name not in args.only:
                continue
            case = {}
            prior.verify.check(work, dict(setup, exact=True, receipts=True), trees, directory,
                               (name, group, entry, history), case, mode="AB", factory=adaptive24.Adaptive)
            result = prior.delivery_results.audit(case)
            rows = [r for r in case["rows"] if r["arm"] == "checkpoint"]
            for r in rows:
                for s in r.get("samples", []):
                    check(s)
            record["cases"][name] = dict(index=i, group=group, audit=result, rows=case["rows"],
                                          reap_ns=case.get("reap_ns"))
            save()
    need(record["cases"] and (not args.only or set(args.only) == record["cases"].keys())
         and build.verify(args.twins.resolve(), directory) == info, "Missing inputs or build drift")
    record["complete"] = True
    save()


def arguments():
    parser = v.lab.arguments()
    for name in ("checkpoint", "ams", "manuals", "guides", "pictures"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--only", action="append")
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--shard", type=int, default=0)
    return parser


def controls(args):
    directory = args.checkpoint.resolve()
    info = build.verify(args.twins.resolve(), directory)
    need(info["audit"], "Use audit mode")
    out = build.native.destination(args.output)
    controls = prior.verify.delivery.controls
    report = dict(binary=info["binary"])
    with v.lab.lab(args, out) as (work, setup, trees):
        engine = adaptive24.Adaptive
        for key, check_case in (("cache", controls.cache_change), ("search", controls.package_order),
                                ("recorder", controls.recorder)):
            report[key] = check_case(work, setup, trees, directory, engine)
        controls.lifetime(work, setup, trees, directory, report, engine)
        v.lab.reset(work/"current")
        prior.verify.delivery.font_control(work, setup, trees, directory, args, report.setdefault("font", {}),
                                            executor=engine, counters=prior.verify.counters)
    (out/"controls.json").write_text(json.dumps(report)+"\n")


if __name__ == "__main__":
    p = arguments()
    p.add_argument("--controls", action="store_true")
    args = p.parse_args()
    if args.controls:
        controls(args)
    else:
        audit(args, prior.witness_corpus.versions)
