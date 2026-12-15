#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Paired, serialized, separately published retained and session workflows."""

import argparse
from pathlib import Path

if __package__:
    from . import checked_editor as editor, check_rolling, bench_experiment
else:
    import checked_editor as editor
    import check_rolling
    import bench_experiment

c = editor.c


def summary(pairs):
    active = pairs[1:]
    result = {}
    for key in ("published_ms", "total_ms"):
        values = {role: [dict(ms=e[role][key]) for e in active] for role in pairs[0]}
        item = result[key] = {role: c.bench.summary(rows) for role, rows in values.items()}
        item["retained_over_session"] = bench_experiment.ratio(list(zip(values["retained"], values["session"])))
        item["including_first_ms"] = {role: round(sum(e[role][key] for e in pairs), 3) for role in pairs[0]}
    previews = [dict(ms=e["session"]["preview_ms"]) for e in active if e["session"]["preview_ms"] is not None]
    result["unverified_preview"] = c.bench.summary(previews) if previews else None
    return result


def cancel_draft(active, files):
    sink = active.pub
    previous = c.native.sha(sink.pdf)

    def cancel(draft):
        sink.current(draft.request)
        sink.cancel(draft.request)

    try:
        active.edit("cancel-draft", files, preview=cancel)
    except c.publication.Refused as exc:
        entry = active.report["edits"][-1]
        c.require(str(exc) == "superseded" and not entry["published"] and
                  entry["preview_ms"] is not None and active.state.worker is None and
                  c.native.sha(sink.pdf) == previous, "Cancellation changed the published PDF")
        active.report["cancelled"] = active.report["edits"].pop()
        print("Verified draft cancellation and unchanged published PDF", flush=True)
    else:
        raise RuntimeError("Cancelled edit published")


def run(args):
    twins, variant = args.twins.resolve(), args.session.resolve()
    tools = c.session.engines(twins, variant)
    paths, build, experiment = tools
    root = c.native.destination(args.output)
    manager, compiler = c.session.build_manager(root) if args.reuse else (None, None)
    report = c.bench.report_header(paths, 120, "strict-edits")
    report.update(build=build, experiment=experiment, manager=compiler, checked=False,
                  manifests={}, edits=[], orders=[], preview=args.preview, overlap=args.overlap_reference)

    def engine():
        c.require(c.session.engines(twins, variant) == tools and
                  (not manager or c.native.sha(manager) == compiler["sha256"]), "Toolchain changed")

    editors = {role: editor.Editor(root / role, paths, manager, report,
                                  retained=role == "retained", check_engine=engine)
               for role in ("retained", "session")}
    pairs = []

    def receive(draft):
        sink = editors["session"].pub
        sink.current(draft.request)
        c.require(draft.status == "unverified" and draft.pdf.startswith(b"%PDF-") and
                  c.native.sha(sink.pdf) == previous, "Draft replaced verified output")

    try:
        for i, (label, files) in enumerate(check_rolling.revisions("math", args.runs)):
            order = list(editors)[::1 if i % 2 == 0 else -1]
            report["orders"].append(order)
            pair = {}
            for key in order:
                sink = editors[key].pub
                previous = c.native.sha(sink.pdf) if i else None
                entry = editors[key].edit(label, files, overlap=args.overlap_reference,
                                          preview=receive if key == "session" and args.preview else None)
                entry["workflow"] = key
                pair[key] = entry
                c.require(entry["overlap"] == bool(i and args.overlap_reference), "Incorrect overlap")
            a, b = (e["builds"]["session"] for e in pair.values())
            c.require(not c.bench.differences(a, b) and a["glyphs"] == b["glyphs"], "Workflow drift")
            row = pair["session"]
            if args.reuse and i:
                c.require(row["builds"]["session"]["decision"] == "hit", "No live session")
            c.require((row["preview_ms"] is not None) == bool(args.preview and i), "Draft status mismatch")
            print("Checked edit", label, order, row["preview_ms"], row["published_ms"], row["total_ms"], flush=True)
            pairs.append(pair)
        report["summary"] = summary(pairs)
        if args.preview:
            cancel_draft(editors["session"], {**files, "closing.tex": b"Cancelled $x=997$.\n"})
        report["checked"] = True
    finally:
        for item in editors.values():
            item.close()
        c.bench.save_report(report, root / "workflow.json")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--twins", type=Path, default=Path("out/twins"))
    cli.add_argument("--session", type=Path, default=Path("out/session"))
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--runs", type=int, default=2)
    cli.add_argument("--reuse", action="store_true")
    cli.add_argument("--preview", action="store_true")
    cli.add_argument("--overlap-reference", action="store_true")
    options = cli.parse_args()
    if not 1 <= options.runs <= 500 or options.preview and not options.reuse:
        cli.error("Supply 1..500 edits and enable --reuse for previews")
    run(options)
