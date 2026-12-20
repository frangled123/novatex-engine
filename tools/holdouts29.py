#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Qualify independent documents on stock, then audit the complete revision streams."""
from pathlib import Path
import subprocess

if __package__:
    from . import preview_engine as profile
else:
    import preview_engine as profile

audit = profile.verify25
source, need, v = audit.holdouts25.source, audit.need, audit.v
BASE = source.DATA/"round29"
SELECTION = "ce5a111dddc37e18bd05381e6769b7f4a19ca70a401b737e38c583163e462e3d"
STOCK = "56e9a1168fc44e1d3ed21fa7e27522a7aeba19ad010f5a86f73e4237cbbda12e"
EDITS = "0a05636b3fe4caa3d5657578a3a1a64c28e0d95045ce1e007cad4293f835fa4c"


def screen(args):
    entries = source.read(BASE/"selection.json", SELECTION)
    out = audit.build.native.destination(args.output)
    records = {}
    with v.lab.lab(args, out) as (work, setup, trees):
        live = work/"current"
        for key, item in entries.items():
            entry = item["staged"]
            files = audit.holdouts25.material(args, item)
            try:
                _, row = v.measure(setup, trees, live, entry, files)
                records[key] = [row[n] for n in ("pages", "passes", "visual", "revision")]
            except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
                reason = audit.study25.m.prior.delivery.old.verify.diagnosis(exc, live, entry[:-4])
                records[key] = [0, reason]
                (out/(key+".reason")).write_text(str(exc))
                log = live/(entry[:-4]+".log")
                if log.exists():
                    (out/(key+".log")).write_bytes(log.read_bytes())
            finally:
                if live.exists():
                    v.lab.reset(live)
            print(key, records[key][:2], flush=True)
            audit.study25.save(out/"stock.json", records)


def trajectory(item, edits, args):
    entry = item["staged"]
    files = audit.holdouts25.material(args, item)
    revisions = [("first", files)]
    for i, (a, b) in enumerate(edits, 1):
        need(a != b and files[entry].count(a.encode()) == 1, "Ambiguous edit")
        files = {entry: files[entry].replace(a.encode(), b.encode())}
        revisions.append((f"revision-{i}", files))
    need(len(revisions) == 4, "Missing edit")
    return revisions


def evaluate(args):
    entries = source.read(BASE/"selection.json", SELECTION)
    qualified = source.read(BASE/"edits.json", EDITS)
    controls = source.read(BASE/"stock.json", STOCK)
    need(controls.keys() == entries.keys() and
         {k for k, data in controls.items() if data[0]} == qualified.keys(), "Omitted stock outcome")
    out = audit.build.native.destination(args.output)
    directory, twins = args.checkpoint.resolve(), args.twins.resolve()
    info = audit.build.verify(twins, directory)
    need(info["audit"], "Instrumented candidate required")
    data = dict(binary=info["binary"], cases={}, complete=False)
    with v.lab.lab(args, out) as (work, setup, trees):
        data.update(trees=trees.indexes, format=setup["format"])
        for index, (key, changes) in enumerate(qualified.items()):
            item = entries[key]
            edits = trajectory(item, changes, args)
            case = {}
            audit.old.prior.verify.check(work, dict(setup, exact=True, receipts=True), trees, directory,
                                         (key, "independent29", item["staged"], edits), case,
                                         mode="AB", factory=profile.Candidate)
            rows = case["rows"]
            evidence = audit.old.prior.delivery_results.audit(case)
            need(len(evidence) == 4 and len({r["visual"] for r in rows[:4]}) == 4 and
                 len({r["revision"] for r in rows[:4]}) == 4 and
                 [rows[0][k] for k in ("pages", "passes", "visual", "revision")] == controls[key],
                 "Stock or revision drift")
            data["cases"][key] = dict(index=index, group="independent29", audit=evidence,
                                      rows=rows, reap_ns=case["reap_ns"])
            audit.study25.save(out/"history.json", data)
    need(info == audit.build.verify(twins, directory), "Engine drift")
    data["complete"] = True
    audit.study25.save(out/"history.json", data)


if __name__ == "__main__":
    parser = v.lab.arguments()
    for name in ("guides", "pictures"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, help="audit the preselected stock passes")
    options = parser.parse_args()
    (evaluate if options.checkpoint else screen)(options)
