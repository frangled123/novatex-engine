#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Rehearse edits, failure and restart on a Chinese mathematics course and its optional worksheets."""

import argparse
from pathlib import Path
import re
import tempfile

if __package__:
    from . import bench, bench_edits, bench_session, build_twins as native, check_twins
else:
    import bench
    import bench_edits
    import bench_session
    import build_twins as native
    import check_twins

require = check_twins.require
ROOT = native.ROOT / "benchmarks/mixing"
UNITS = ("balance", "modes", "energy", "choices", "noise", "inverse", "network", "check")
HISTORY = ("first", "ruler", "insert", "restart", "undo")
INSERT = br"""\clearpage
\noindent Calibration note.\par
\immediate\write\cards{insert-\thepage}
""" + "两个量杯的零点偏差必须分别记录。读数相减以前先校准两侧的标尺。\n".encode()


def plan(size):
    require(size in ("short", "course", "stress"), "Unexpected edition")
    return ((1, 8) if size == "short" else tuple(range(1, 9))), 12 if size == "stress" else 0


def sources(size, step):
    units, sheets = plan(size)
    require(step in HISTORY, "Unexpected step")
    files = {p.name: p.read_bytes() for p in ROOT.glob("*.tex")}
    for i, name in enumerate(UNITS, 1):
        key = name + ".tex"
        if i not in units:
            del files[key]
            files["main.tex"] = files["main.tex"].replace(("\\input{" + key + "}\n").encode(), b"")
            continue
        for j in range(1, sheets + 1):
            files[key] += f"\\sheet{{{i}}}{{{j}}}{{{i*100+j}}}\n".encode()
    if step in ("ruler", "insert", "restart"):
        require(files["parameters.tex"].count(b"1.25") == 1, "Ambiguous ruler edit")
        files["parameters.tex"] = files["parameters.tex"].replace(b"1.25", b"0.55")
    if step in ("insert", "restart"):
        key = UNITS[units[len(units)//2]-1] + ".tex"
        files[key] = INSERT + files[key]
    return files


def layout(size, step):
    units, sheets = plan(size)
    cards, contents = [], []
    for i in units:
        if step in ("insert", "restart") and i == units[len(units)//2]:
            cards.append(f"insert-{len(cards)+2}")
        contents.append(len(cards)+2)
        cards.append(f"unit-{i}-{len(cards)+2}")
        for j in range(1, sheets + 1):
            cards.append(f"set-{i}-{j}-{len(cards)+2}")
    return cards, contents


def destinations(bookmarks, pages, toc, cards):
    require([b["target"].get("page") for b in bookmarks] == toc, "Wrong outline destinations")
    targets = [{a["target"].get("page") for a in p["links"]} for p in pages]
    require(set(toc) <= targets[0] and toc[-1] in targets[toc[0]-1]
            and toc[0] in targets[toc[-1]-1], "Stale or missing chapter links")
    # A plain \label after an unnumbered appendix still links to the
    # preceding chapter. Correct printed page numbers do not detect that.
    for n, (kind, dest) in enumerate(zip(["cover", *cards], targets, strict=True), 1):
        if not kind.startswith("insert-"):
            require(len(pages) in dest, f"Wrong final link on page {n}")


def validate(folder, size, step, pages):
    cards, toc = layout(size, step)
    count = len(cards) + 1
    require(len(pages) == count, f"Unexpected pagination {len(pages)}, expected {count}")
    require((folder / "main.cards").read_text().splitlines() == cards, "Changed write sequence")
    aux = (folder / "main.aux").read_text(encoding="utf-8")
    labels = re.findall(r"\\newlabel\{terminal\}\{\{[^}]*\}\{(\d+)\}", aux)
    require(labels == [str(count)] and r"\newlabel{eq:balance}" in aux, "Stale terminal or equation")
    data = (folder / "main.toc").read_text(encoding="utf-8")
    positions = [int(x) for x in re.findall(r"\}\{(\d+)\}\{section\.\d+\}", data)]
    require(positions == toc, f"Unexpected section pages {positions}")
    for index, page in enumerate(pages):
        words = " ".join(page["words"])
        require(any(name.startswith("FandolSong") for name in page["fonts"]), f"No Chinese on {index+1}")
        if index and cards[index-1].startswith("insert-"):
            require("Calibration note." in words, "Missing insert")
            continue
        require(f"Final page {count}." in words, f"Stale printed page on {index+1}")
        if index == 0:
            require("两杯之间" in words.replace(" ", "") and page["links"], "Missing title or links")
            continue
        require("XITSMath-Regular" in page["fonts"], f"Missing XITS on {index+1}")
        key, unit, *rest = cards[index-1].split("-")
        if key == "unit":
            require(f"Unit {unit}." in words and rf"\newlabel{{unit:{unit}}}" in aux, "Wrong lesson")
        else:
            sheet = int(rest[0])
            require(f"Set {unit}.{sheet}." in words and f"Sample {int(unit)*100+sheet}." in words,
                    "Wrong parameter on worksheet")
    return dict(pages=count, contents=toc, writes=len(cards))


def build(engine, folder, files, before, size, step, row, report):
    bench_session.stage(folder, files)
    require(bench.auxiliary_state(folder) == before, "Inconsistent retained history")
    row["aux_before"] = before
    # Do not let a previous write receipt satisfy this build.
    (folder / "main.cards").unlink(missing_ok=True)
    bench.compile_project(engine, folder, row, before or None)
    row.update(bench.fingerprint(folder / "main.pdf", 120, include_words=True))
    row["controls"] = validate(folder, size, step, row["pages"])
    destinations(row["bookmarks"], row["pages"], row["controls"]["contents"], layout(size, step)[0])
    for page in row["pages"]:
        del page["words"]
    row["cards_sha256"] = native.sha(folder / "main.cards")
    row["manifest_sha256"] = bench.measurements.register_inputs(folder, report["manifests"])
    inputs = report["manifests"][row["manifest_sha256"]]["files"]
    actual = [(f["name"], f["sha256"]) for f in inputs if f["scope"] == "project"]
    require(sorted(actual) == sorted(bench_edits.identify(files)["source_sha256"].items()),
            "Inconsistent source set")
    require(any(f["name"] == "tikz.sty" for f in inputs), "No TikZ")
    # Keep the full glyph IDs as an additional check, one page at a time.
    with bench.pdf_semantics.pymupdf.open(folder / "main.pdf") as pdf:
        row["glyphs"] = [bench.measurements.digest(bench.pdf_semantics.glyph_trace(p)) for p in pdf]


def compare(a, b):
    return bench.differences(a, b) + [k for k in ("controls", "glyphs", "cards_sha256", "manifest_sha256")
                                      if a[k] != b[k]]


def check_change(step, old, row):
    if step in ("restart", "undo"):
        require(not compare(old, row), "Restart or undo lost original evidence")
    elif step == "ruler":
        changes = [i+1 for i, (x, y) in enumerate(zip(old["pages"], row["pages"], strict=True))
                   if x["pixels"] != y["pixels"]]
        require(changes == [2] and old["glyphs"] == row["glyphs"], "Incorrect drawing-only edit")
    elif step == "insert":
        require(len(row["pages"]) == len(old["pages"]) + 1, "Insert did not move references")


def diagnostic(paths, out, files, saved):
    before = native.sha(saved)
    name = "balance.tex"
    faulty = dict(files)
    lines = files[name].splitlines(keepends=True)
    lines.insert(2, b"\\InvalidBalanceCommand\n")
    faulty[name] = b"".join(lines)
    record = dict(file=name, line=3, rejected=[], **bench_edits.identify(faulty))
    for role, engine in paths.items():
        folder = out / ("error-" + role)
        bench_session.stage(folder, faulty)
        try:
            bench.compile_project(engine, folder, {})
        except RuntimeError:
            log = (folder / "main.log").read_text(errors="replace")
            require(name + ":3: Undefined control sequence" in log and "InvalidBalanceCommand" in log,
                    "Unexpected error location")
            require(native.sha(saved) == before, "Last good PDF changed")
            record["rejected"].append(role)
        else:
            raise RuntimeError("Invalid chapter succeeded")
    return record


def run(args):
    paths, record = check_twins.verify_install(args.twins.resolve())
    out = native.destination(args.output)
    report = bench.report_header(paths, 120, "mixing")
    report.update(checked=False, build=record, edition=args.size, pairs=[], manifests={})
    report["runner_sha256"][Path(__file__).name] = native.sha(Path(__file__))
    working, saved = out / "working", out / "last-good.pdf"
    seen, before = {}, {}
    try:
        for i, step in enumerate(HISTORY):
            files = sources(args.size, step)
            if step == "restart":
                report["diagnostic"] = diagnostic(paths, out, files, saved)
                working, before = out / "restarted", {}
            pair = dict(step=step, order=list(paths)[::(-1 if i % 2 else 1)],
                        builds={}, **bench_edits.identify(files))
            report["pairs"].append(pair)
            for role in pair["order"]:
                folder = working if role == "candidate" else out / ("clean-" + step)
                row = pair["builds"][role] = {}
                build(paths[role], folder, files, before if role == "candidate" else {},
                      args.size, step, row, report)
            ref, current = [pair["builds"][role] for role in ("reference", "candidate")]
            pair["differences"] = compare(ref, current)
            require(not pair["differences"], f"Changed PDF or writes {pair['differences']}")
            if i:
                check_change(step, seen["first" if step == "undo" else HISTORY[i-1]], current)
            seen[step], before = current, current["aux"]
            with tempfile.TemporaryDirectory(dir=out) as tmp:
                path = Path(tmp) / "next.pdf"
                path.write_bytes((working / "main.pdf").read_bytes())
                require(native.sha(path) == current["pdf_sha256"], "Unverified PDF")
                path.replace(saved)
            print("Mixing", args.size, step, current["controls"], "passes", ref["passes"], current["passes"],
                  flush=True)
        require(check_twins.verify_install(args.twins.resolve())[1] == record, "Engine changed")
        report["checked"] = True
    finally:
        bench.save_report(report, out / "mixing.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--size", choices=("short", "course", "stress"), default="course")
    run(parser.parse_args())
