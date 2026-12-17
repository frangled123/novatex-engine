#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Same token identity, mutation, diagnostic and callback controls as #76."""
import json
from pathlib import Path

if __package__:
    from . import build_continuation as build, verify_token_bodies as previous
else:
    import build_continuation as build
    import verify_token_bodies as previous

need = previous.need


def decode(raw):
    row = previous.decode(raw)
    line, = [s for s in raw.splitlines() if s.startswith(b"NVRUN ")]
    return audit_run(row, list(map(int, line.split()[1:])))


def audit_run(row, counters):
    install, writers, cold, suppressed, continued, runs, lost, limit = counters
    need(min(install, writers, cold, suppressed, continued, runs, lost, limit) >= 0 and
         row["calls"] == row["reuse"] + install + cold + suppressed and
         0 < runs <= continued < row["hits"] and runs <= row["hits"]-continued and
         row["bodies"] <= install and writers <= row["invalidations"], "Unbalanced cursor report")
    return dict(row, install=install, writers=writers, cold=cold, suppressed=suppressed,
                continued=continued, runs=runs, lost=lost, limit=limit, crossings=install+writers)


def combined(sample):
    if "spans" in sample:
        values = b" ".join(str(n).encode() for n in sample["spans"])
        audit_run(previous.decode(b"NVSPAN "+values), sample["runs"])
    else:
        need("runs" not in sample, "Detached cursor counters")


def run(args):
    directory = args.checkpoint.resolve()
    info = build.verify(args.twins.resolve(), directory)
    need(info["audit"], "Expected native differential checks")
    out = build.native.destination(args.output)
    report = dict(build=info, complete=False)
    try:
        with previous.v.lab.lab(args, out) as (work, setup, trees):
            previous.audit(work, setup, trees, directory/"checkpoint", report, parse=decode)
        need(info == build.verify(args.twins.resolve(), directory), "Changed build")
        report["complete"] = True
    finally:
        (out/"runs.json").write_text(json.dumps(report))


if __name__ == "__main__":
    parser = previous.v.lab.arguments()
    parser.add_argument("--checkpoint", type=Path, required=True)
    run(parser.parse_args())
