#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Serial Williams blocks. Audit binaries and shared CI clocks are ineligible."""
import json
import os
from pathlib import Path
import platform
import subprocess

if __package__:
    from . import guard_cost, witness_corpus
else:
    import guard_cost
    import witness_corpus

prior, build, v, need = guard_cost.prior, guard_cost.build, guard_cost.v, guard_cost.need
boot = guard_cost.dependencies.verify_boot
ARMS = ("stock", "off", "oldAB", "priorABKZ", "K", "Z", "ZL", "AB", "ABZ", "ABK", "ABKZ", "ABZLD")
STATELESS = ("stock", "off", "K", "Z", "ZL")
HOLDERS = (*boot.verify.MODES, "ABZLD")


def start(arm, stack, setup, engines):
    legacy, previous, directory = engines
    if arm == "oldAB":
        return prior.start("AB", stack, setup, (legacy, None, directory, None))
    if arm == "priorABKZ":
        return prior.start("ABKZ", stack, setup, (legacy, None, previous, None))
    if arm in ("stock", "off"):
        return directory, None
    if arm in STATELESS:
        return directory, guard_cost.boot_cost.standalone("1" if "L" in arm else "0",
                                                         inflate="Z" in arm, bodies="K" in arm)
    need(arm in HOLDERS, "Unregistered experiment")
    factory = guard_cost.dependencies.Efficient if arm == "ABZLD" else boot.verify.witness.Reviewed
    return directory, stack.enter_context(factory(directory, setup["stock"], bodies="K" in arm,
                                                  inflate="Z" in arm))


def capture(row, runner):
    # Protocol receipts only. Do not attribute an inherited prefix to a
    # second decode. Do not synthesize dispatch counts from the arm name.
    if row["outcome"] == "ok" and row["arm"] in HOLDERS:
        passes = runner.history[-row["passes"]:]
        need(len(passes) == row["passes"], "Missing launch")
        row["dispatch"] = [[s["candidate"], s["kernel"], s["loader"], s.get("startup", "off"),
                            s.get("retired"), s.get("validation", {}).get("retained_bytes", 0)]
                           for s in passes]


def builds(twins, engines):
    legacy, previous, directory = engines
    old = prior.build.old.previous.verify(twins, legacy)
    last = prior.build.verify(twins, previous)
    current = build.verify(twins, directory)
    saved = json.loads((witness_corpus.DATA/"arena.json").read_text())["builds"]
    for key, record in (("legacy", old), ("engine", last)):
        need(saved[key]["binary"] == record["binary"] and saved[key]["inputs"] == record["inputs"],
             "Different historical control")
    for root, data in zip(engines, (old, last, current)):
        need(not data["audit"] and data["ledger"] == current["ledger"] and
             data["inputs"]["reference"] == current["erased"] and
             data["inputs"]["format"] == current["inputs"]["format"], "Different controls")
        symbols = subprocess.check_output(["nm", "-S", root/"checkpoint"])
        need(b" cp_macros\n" not in symbols and b" nv_data\n" not in symbols, "Instrumented build")
    return dict(engine=current, legacy=old, previous=last)


def run(args):
    twins = args.twins.resolve()
    engines = tuple(p.resolve() for p in (args.legacy, args.previous, args.checkpoint))
    identity = builds(twins, engines)
    out = build.native.destination(args.output)
    report = dict(identity, arch=platform.machine(), arms=list(ARMS), groups=[],
                  cold=args.cold, finished=False)

    def save():
        tmp = out/"pending.json"
        tmp.write_text(json.dumps(report, separators=(",", ":")))
        os.replace(tmp, out/"measurements.json")

    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            need(identity["engine"]["erased"] == prior.g.sha(setup["stock"]), "Wrong original")
            report.update(trees=trees.indexes, format=setup["format"])
            original = trees.arms["B"]
            need(not any(k.startswith("NOVATEX_") for k in original), "Inherited switch")
            for index, (key, kind, entry, versions, _) in enumerate(witness_corpus.versions(args)):
                if args.only and key not in args.only:
                    continue
                group = dict(id=key, index=index, group=kind, rows=[], completed=False,
                             edits=[s[0] for s in versions])
                report["groups"].append(group)
                empty = None
                try:
                    if args.cold:
                        refs, empty = prior.empty_reference(work, setup, trees, entry, versions[0][1], group)
                    else:
                        refs = prior.delivery.references(work, setup, trees, entry, versions, group)
                    for number in range(2 if refs else 1):
                        prior.block(work, dict(setup, exact=True, receipts=True), trees, engines, group, entry, versions,
                                    refs, number, empty, arms=ARMS, start_arm=start, capture=capture)
                        save()
                finally:
                    trees.arms["B"] = original
                group["completed"] = True
                save()
            need(report["groups"] and (not args.only or set(args.only) == {g["id"] for g in report["groups"]}),
                 "Missing selection")
            need(identity == builds(twins, engines), "Changed binary")
        report.update(finished=True, isolated=True)
    finally:
        save()


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.description = __doc__
    for key in ("legacy", "checkpoint", "previous", "ams", "manuals", "guides", "pictures"):
        parser.add_argument("--"+key, type=Path, required=True)
    parser.add_argument("--cold", action="store_true")
    parser.add_argument("--only", action="append")
    run(parser.parse_args())
