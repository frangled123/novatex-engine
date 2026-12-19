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


if __name__ == "__main__":
    parser = v.lab.arguments()
    for name in ("guides", "pictures"):
        parser.add_argument("--"+name, type=Path, required=True)
    screen(parser.parse_args())
