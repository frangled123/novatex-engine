#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Reconcile clean, retained and candidate histories, including failures and undo."""
import json
import os
from pathlib import Path

if __package__:
    from . import dependencies, delivery_results, witness_corpus
else:
    import dependencies
    import delivery_results
    import witness_corpus

boot = dependencies.verify_boot
v, verify, build, need = boot.v, boot.verify, boot.build, boot.need
JOINT = "ABZLD"


def run(args):
    directory, twins = args.checkpoint.resolve(), args.twins.resolve()
    version = build.verify(twins, directory)
    need(version["audit"] and 0 <= args.shard < args.count, "Need matching audit build and valid shard")
    out = build.native.destination(args.output)
    report = dict(build=version, results={}, mode=args.mode, complete=False)

    def save():
        path = out/"pending.json"
        path.write_text(json.dumps(report, separators=(",", ":")))
        os.replace(path, out/"proof.json")

    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            joint = args.mode == JOINT
            for index, (key, group, entry, _, history) in enumerate(witness_corpus.versions(args)):
                if index % args.count != args.shard or args.only and key not in args.only:
                    continue
                item = report["results"][key] = dict(index=index)
                verify.check(work, dict(setup, exact=True, receipts=True), trees, directory, (key, group, entry, history),
                             item, mode="ABZ" if joint else args.mode,
                             factory=dependencies.Efficient if joint else verify.witness.Reviewed)
                delivery_results.audit(item)
                save()
            need(report["results"] and (not args.only or set(args.only) == report["results"].keys()),
                 "Unexpected audited inputs")
        need(version == build.verify(twins, directory), "Changed engine")
        report["complete"] = True
    finally:
        save()


if __name__ == "__main__":
    parser = v.lab.arguments()
    for name in ("checkpoint", "ams", "manuals", "guides", "pictures"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--only", action="append")
    parser.add_argument("--mode", choices=(*verify.MODES, JOINT), default=JOINT)
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--shard", type=int, default=0)
    run(parser.parse_args())
