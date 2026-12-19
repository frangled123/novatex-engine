#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Final clean, retained and instrumented candidate histories on the same host."""
from pathlib import Path

if __package__:
    from . import adaptive25 as policy, verify_adaptive24 as old, study25, holdouts25
else:
    import adaptive25 as policy
    import verify_adaptive24 as old
    import study25
    import holdouts25

need, v, build = old.need, old.v, policy.bulk.build
ENGINE = policy.Bounded


def versions(args):
    yield from study25.m.corpus24.versions(args)
    yield from holdouts25.versions(args)


def run(args, factory=ENGINE):
    directory, twins = args.checkpoint.resolve(), args.twins.resolve()
    info = build.verify(twins, directory)
    need(info["audit"] and 0 <= args.shard < args.count, "Expected audit shard")
    out = build.native.destination(args.output)
    record = dict(binary=info["binary"], cases={}, complete=False, shard=args.shard, count=args.count)
    with v.lab.lab(args, out) as (work, setup, trees):
        record.update(trees=trees.indexes, format=setup["format"])
        for index, (key, kind, entry, _, history) in enumerate(versions(args)):
            if index % args.count != args.shard or args.only and key not in args.only:
                continue
            case = {}
            old.prior.verify.check(work, dict(setup, exact=True, receipts=True), trees, directory,
                                   (key, kind, entry, history), case, mode="AB", factory=factory)
            receipt = old.prior.delivery_results.audit(case)
            for row in case["rows"]:
                if row["arm"] == "checkpoint":
                    for sample in row.get("samples", []):
                        old.check(sample)
            record["cases"][key] = dict(index=index, group=kind, audit=receipt,
                                        rows=case["rows"], reap_ns=case.get("reap_ns"))
            study25.save(out/"proof.json", record)
    need(record["cases"] and (not args.only or set(args.only) == record["cases"].keys()) and
         build.verify(twins, directory) == info, "Missing cases or build drift")
    record["complete"] = True
    study25.save(out/"proof.json", record)


def safeguards(args, factory=ENGINE):
    directory = args.checkpoint.resolve()
    info = build.verify(args.twins.resolve(), directory)
    need(info["audit"], "Expected audit")
    out = build.native.destination(args.output)
    controls = old.prior.verify.delivery.controls
    report = dict(binary=info["binary"])
    with v.lab.lab(args, out) as (work, setup, trees):
        for key, check in (("cache", controls.cache_change), ("search", controls.package_order),
                           ("recorder", controls.recorder)):
            report[key] = check(work, setup, trees, directory, factory)
        controls.lifetime(work, setup, trees, directory, report, factory)
        v.lab.reset(work/"current")
        old.prior.verify.delivery.font_control(work, setup, trees, directory, args, report.setdefault("font", {}),
                                               executor=factory, counters=old.prior.verify.counters)
        study25.save(out/"controls.json", report)


if __name__ == "__main__":
    p = old.arguments()
    p.add_argument("--controls", action="store_true")
    args = p.parse_args()
    (safeguards if args.controls else run)(args)
