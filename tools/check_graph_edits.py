#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Generate a new chapter graph and check both directions of each live reference."""

import argparse
from pathlib import Path
import random
import re

if __package__:
    from . import checked_editor as editor
else:
    import checked_editor as editor

c = editor.c


def project(seed, reading, parts, extra=False):
    rng = random.Random(seed)
    index, first, middle, end, insert = [f"note-{n}.tex" for n in rng.sample(range(100000), 5)]
    # Keys and filenames play no part in the session admission rule.
    opening = (r"\refstepcounter{equation}\label{begin}Start. Last item \ref{end} on page "
               r"\pageref{end}. For $\alpha=4$ take $\frac{\alpha}{2}$." + "\r\n")
    observations = "Morning. " + (r"\refstepcounter{equation}\label{more}Extra. " if extra else "")
    if extra:
        observations += "Recorded data. " * 320
    closing = (r"\refstepcounter{equation}\label{end}Last. Start item \ref{begin} on page "
               r"\pageref{begin}. Reading " + str(reading) + r".\[\sqrt{x_1}+\sum_{i=1}^{3} i=9\]" + "\n")
    records = {"start": (first, opening), "middle": (middle, observations),
               "last": (end, closing), "extra": (insert, "Interlude.")}
    names = [records[key][0] for key in parts]
    files = {"main.tex": c.AMS + c.START, "body.tex": ("\\input{" + index + "}\r\n").encode(),
             index: "\\newpage\r\n".join("\\input{" + name + "}\r\n" for name in names).encode()}
    files.update({records[k][0]: records[k][1].encode() for k in parts})
    return files


def trace(seed, short=False):
    abc = ("start", "middle", "last")
    for number, (name, parts, extra) in enumerate([
        ("seed", abc, False), ("leaf", abc, False),
        ("grow", abc, True), ("after-growth", abc, True),
        ("add", ("start", "extra", "middle", "last"), False),
        ("reorder", ("middle", "last", "extra", "start"), False),
        ("remove", ("middle", "last", "start"), False),
        ("after-remove", ("middle", "last", "start"), False),
        ("undo", abc, False), ("redo", abc, False),
    ]):
        if short and number >= 4:
            break
        yield name, project(seed, 40 + ({"undo": 0, "redo": 1}.get(name, number)), parts, extra)


def held_out():
    """Independent topology and language, no generator or names shared with the trace."""
    files = {"main.tex": c.CJK + c.START,
             "body.tex": b"\\input{pier.tex}\n\\newpage\n\\input{week.tex}\n",
             "pier.tex": ("潮间带的面积随时间变化。\n" + r"\refstepcounter{equation}\label{begin}"
                          r"Start. Last item \ref{end} on page \pageref{end}.").encode(),
             "week.tex": b"\\input{june.tex}\n\\input{july.tex}\n",
             "june.tex": r"六月的平均值为 $\frac{\alpha+\beta}{2}$。".encode(),
             "july.tex": br"\refstepcounter{equation}\label{end}Last. Start item \ref{begin} on page "
                         br"\pageref{begin}. Reading 52."}
    yield "seed", files
    yield "june", {**files, "june.tex": r"六月的平均值为 $\frac{\alpha+2\beta}{3}$。".encode()}
    yield "reverse", {**files, "july.tex": files["july.tex"].replace(b"52", b"73")}


def validate(files, folder, row):
    aux = (folder / "main.aux").read_bytes()
    pages = c.bench.run(["pdftotext", "main.pdf", "-"], folder).decode().split("\f")[:-1]
    pages = [" ".join(p.split()) for p in pages]
    c.require(len(pages) == len(row["pages"]), "Wrong page count")
    order, _ = c.layout(files)
    labels = re.findall(rb"\\label\{([a-z]+)\}", b"".join(files[n] for n in order))
    links = {}
    for label, marker in ((b"begin", "Start."), (b"end", "Last.")):
        positions = [i for i, text in enumerate(pages, 1) if marker in text]
        c.require(len(positions) == 1 and labels.count(label) == 1, "Ambiguous target")
        number, page = labels.index(label) + 1, positions[0]
        expected = b"\\newlabel{" + label + ("}{{%d}{%d}" % (number, page)).encode()
        c.require(aux.count(expected) == 1, "Wrong cross-chapter auxiliary")
        links[label.decode()] = (number, page)
    first, last = links["begin"], links["end"]
    value = re.search(rb"Reading (\d+)\.", b"".join(files.values()))[1].decode()
    c.require(f"Last item {last[0]} on page {last[1]}." in pages[first[1]-1]
              and f"Start item {first[0]} on page {first[1]}." in pages[last[1]-1]
              and f"Reading {value}." in pages[last[1]-1], "Wrong printed cross-reference")
    row["targets"] = links


def run(args):
    root = c.native.destination(args.output)
    paths, build, experiment = c.session.engines(args.twins.resolve(), args.session.resolve())
    manager, compiler = c.session.build_manager(root) if args.reuse else (None, None)
    report = c.bench.report_header(paths, 120, "graph-edits")
    report.update(checked=False, build=build, experiment=experiment, seed=args.seed, held_out=args.held_out,
                  manager=compiler, edits=[], manifests={}, adaptive=args.adaptive)

    def guard():
        c.require(c.session.engines(args.twins.resolve(), args.session.resolve()) == (paths, build, experiment)
                  and (not manager or c.native.sha(manager) == compiler["sha256"]), "Changed engines")

    editors = {key: editor.Editor(root / key, paths, manager, report, retained=key == "retained",
                                   adaptive=args.adaptive and key == "session", check_engine=guard)
               for key in ("retained", "session")}
    totals = {key: 0 for key in editors}
    entries = {}
    try:
        sequence = held_out() if args.held_out else trace(args.seed, args.short)
        for i, (label, files) in enumerate(sequence):
            for key in list(editors)[::1 if i % 2 == 0 else -1]:
                result = editors[key].edit(label, files, validate=validate)
                result["workflow"] = key
                totals[key] += result["total_ms"]
                if key == "session":
                    entries[label] = result
            result = entries[label]
            row = result["builds"]["session"]
            c.require(result["graph"] and set(result["graph"]["readers"]) == {"begin", "end"},
                      "Missing reference graph")
            c.require(all(e["revision"] == result["revision"] and e["differences"] == {} and
                          e["builds"]["session"]["targets"] == row["targets"]
                          for e in report["edits"][-2:]), "Different project or result")
            if args.reuse and not args.adaptive:
                reasons = {"grow": "rerun-required", "add": "lookup-set-changed",
                           "reorder": "input-order-changed", "remove": "lookup-set-changed",
                           "undo": "input-order-changed"}
                expected = "first" if not i else ("fallback" if label in reasons else "hit")
                c.require(row["decision"] == expected and row.get("reason") == reasons.get(label),
                          f"Unexpected {label} {row['decision']} {row.get('reason')}")
            if label == "grow":
                c.require(len(row["pages"]) > 3 and row["targets"]["end"][0] == 3
                          and row["passes"] >= 2, "Missing propagation")
                c.require(result["graph"]["labels"]["begin"] in result["affected"] and
                          result["graph"]["labels"]["begin"] not in result["changed"],
                          "Unchanged forward reader was not invalidated")
            if label in ("undo", "redo"):
                old = entries["seed" if label == "undo" else "leaf"]
                c.require(result["revision"] == old["revision"] and
                          row["pages"] == old["builds"]["session"]["pages"], "Stale undo")
            print("Checked graph", label, row["targets"], row["decision"], row.get("reason", "-"),
                  result.get("deferred", "-"), row["passes"], flush=True)
        report.update(checked=True, totals_ms=totals)
        print("Graph totals including setup", totals, flush=True)
    finally:
        for item in editors.values():
            item.close()
        c.bench.save_report(report, root / "graphs.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--twins", type=Path, default=Path("out/twins"))
    parser.add_argument("--session", type=Path, default=Path("out/session"))
    parser.add_argument("--seed", type=int, default=179)
    parser.add_argument("--short", action="store_true")
    parser.add_argument("--held-out", action="store_true")
    parser.add_argument("--reuse", action="store_true")
    parser.add_argument("--adaptive", action="store_true")
    options = parser.parse_args()
    if options.adaptive and not options.reuse:
        parser.error("--adaptive requires --reuse")
    run(options)
