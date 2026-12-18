#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the new kernel with the existing initialization and document holders."""
import json
from pathlib import Path

if __package__:
    from . import frame_corpus as corpus, verify_delivery as delivery, verify_frames as frames
else:
    import frame_corpus as corpus
    import verify_delivery as delivery
    import verify_frames as frames

v, need, build = frames.v, frames.need, frames.build


class Integrated(delivery.Integrated):
    def __call__(self, command, folder, env, stem, files):
        sample, raw, end = super().__call__(command, folder, dict(env, NOVATEX_FRAME_MODE="FSD"), stem, files)
        if "spans" in sample:
            sample["frames"] = frames.decode(raw)
        else:
            need(b"NVFRAME " not in raw, "Detached dispatch trace")
        return sample, raw, end


def counters(sample):
    need(("spans" in sample) == ("frames" in sample) and "runs" not in sample, "Mixed kernel trace")
    if "frames" in sample:
        c = sample["frames"]
        need(c["hits"] == sample["spans"][0] and min(c[k] for k in
             ("groups", "template_hits", "direct", "scan_direct", "delivered", "main_direct")) > 0,
             "Missing joint execution")


def run(args):
    directory = args.checkpoint.resolve()
    version = build.verify(args.twins.resolve(), directory)
    need(version["audit"], "Use the audit binary")
    out = build.native.destination(args.output)
    report = dict(build=version, results={}, complete=False)
    options = dict(executor=Integrated, counters=counters)
    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            if args.controls:
                delivery.safeguards(work, setup, trees, directory, args, report.setdefault("controls", {}))
                # Recorder damage intentionally leaves a populated project.
                # The first clean font run must start like the other histories.
                current = work/"current"
                if current.exists():
                    print("Isolating recorder outputs", sorted(p.name for p in current.iterdir()), flush=True)
                    v.lab.reset(current)
                delivery.font_control(work, setup, trees, directory, args, report.setdefault("fonts", {}),
                                      **options)
            else:
                for key, kind, entry, _, history in corpus.versions(args):
                    if args.only and key not in args.only:
                        continue
                    delivery.check(work, setup, trees, directory, (key, kind, entry, history),
                                   report["results"].setdefault(key, {}), **options)
                    (out/"proof.json").write_text(json.dumps(report))
                need(not args.only or set(args.only) == report["results"].keys(), "Unknown project")
        need(version == build.verify(args.twins.resolve(), directory), "Binary drift")
        report["complete"] = True
    finally:
        (out/"proof.json").write_text(json.dumps(report))


if __name__ == "__main__":
    parser = v.lab.arguments()
    for name in ("checkpoint", "tenkana", "ams", "manuals"):
        parser.add_argument("--"+name, type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--only", action="append")
    mode.add_argument("--controls", action="store_true")
    run(parser.parse_args())
