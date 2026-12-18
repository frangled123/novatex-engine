#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Replay the stock-only prescreen. Keep the observed reason even on a mismatch."""
import json
from pathlib import Path
import subprocess

if __package__:
    from . import witness_corpus as corpus, delivery_benchmark as bench
else:
    import witness_corpus as corpus
    import delivery_benchmark as bench

v, need = bench.v, bench.need


def run(args):
    original, chosen, saved = corpus.registration()
    roots = corpus.locations(args)
    seen = {}
    out = args.output.resolve()
    out.mkdir()
    target = "edits" if args.edits else "screen"
    with v.lab.lab(args, out) as (work, setup, trees):
        live = work/"current"
        for key, item in (chosen if args.edits else original).items():
            if args.only and key not in args.only:
                continue
            if args.edits:
                entry = item["entry"]
                steps = corpus.history(roots, item, saved["edits"][key])
            else:
                entry = "review-"+key+".tex"
                files = {entry: corpus.content(roots, item)}
                files.update({k: corpus.content(roots, f) for k, f in item.get("includes", {}).items()})
                steps = [("first", files)]
            try:
                results = []
                for _, files in steps:
                    _, row = v.measure(setup, trees, live, entry, files)
                    results.append([row["pages"], row["passes"], row["visual"], row["revision"]])
                seen[key] = results if args.edits else results[0][:3]
            except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
                reason = bench.old.verify.diagnosis(exc, live, Path(entry).stem)
                seen[key] = [0, reason]
                log = live/Path(entry).with_suffix(".log")
                if log.is_file():
                    (out/(key+".log")).write_bytes(log.read_bytes())
            finally:
                if live.exists():
                    v.lab.reset(live)
            print(key, seen[key], flush=True)
            (out/"stock.json").write_text(json.dumps(seen))
            expected = saved[target][key]
            if not args.edits and not expected[0]:
                # The last member is a human diagnosis from the TeX log.
                expected = expected[:2]
            need(seen[key] == expected, "Changed stock screening "+key)
    need(seen.keys() == (set(args.only) if args.only else saved[target].keys()), "Missing inputs")


if __name__ == "__main__":
    parser = v.lab.arguments()
    for name in ("guides", "pictures"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--edits", action="store_true")
    parser.add_argument("--only", action="append")
    run(parser.parse_args())
