#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Check two unrelated trusted input trees, including a mixed-script math article."""

import argparse
from pathlib import Path

if __package__:
    from . import chapter_replay as c
else:
    import chapter_replay as c


def source(chinese):
    if chinese:
        return {"main.tex": c.CJK + c.START,
                "body.tex": b"\\input{measure.tex}\n\\newpage\n\\input{closing.tex}\n",
                "measure.tex": b"\\input{axis.tex}\n\\input{sum-4.tex}\n",
                "axis.tex": "小船从桥下出发。每段距离是 $s=3x$ 米。\n".encode(),
                "sum-4.tex": "分段相加得到\n\\[s_1+s_2=6x\\]\n".encode(),
                "closing.tex": "回到桥下再测一次。结果是 $x=2$。\n".encode()}
    return {"main.tex": c.MAIN + b"\\usepackage{amsmath}\n" + c.START,
            "body.tex": b"\\input{route.tex}\n",
            "route.tex": b"\\input{entry.tex}\n\\newpage\n\\input{far-bank.tex}\n",
            "entry.tex": b"Following a bend we measured $v=2t$.\n",
            "far-bank.tex": b"Across the river.\n\\[d=t^2\\]\n"}


def edits(seed, chinese):
    if chinese:
        yield "inline", {**seed, "axis.tex": "两岸之间的距离是 $s=4x$ 米。\n".encode()}
        yield "display", {**seed, "sum-4.tex": "核对两段距离\n\\[s_1+s_2=3x+3x\\]\n".encode()}
    else:
        yield "leaf", {**seed, "far-bank.tex": b"At the wharf.\n\\[d=t^2+1\\]\n"}
    yield "undo", dict(seed)
    if chinese:
        yield "macro", {**seed, "closing.tex": br"\newcommand{\dist}{3}Distance $\dist$."}
    else:
        yield "reorder", {**seed, "route.tex": b"\\input{far-bank.tex}\n\\newpage\n\\input{entry.tex}\n"}


def check(report, chinese):
    initial = report["seed"]["builds"]["clean"]["pages"]
    c.require(len(initial) == 2, "Unexpected pagination")
    if chinese:
        c.require({"FandolSong-Regular", "XITSMath-Regular"} <= set(initial[0]["fonts"]),
                  "Missing CJK or math font")
    for entry in report["edits"]:
        label = entry["step"]
        row = entry["builds"]["session"]
        expected = {"macro": "outside-grammar", "reorder": "input-order-changed"}.get(label)
        c.require(row["decision"] == ("fallback" if expected else "hit")
                  and row.get("reason") == expected, f"Unexpected decision for {label}")
        if not expected:
            changes = [i for i, (a, b) in enumerate(zip(initial, row["pages"], strict=True)) if a != b]
            c.require(changes == ([] if label == "undo" else [0 if chinese else 1]), "Stale leaf")
    print("Verified input tree", "CJK" if chinese else "nested", report["cost"], flush=True)


def run(args):
    twins, session = args.twins.resolve(), args.session.resolve()
    paths, build, variant = c.session.engines(twins, session)
    root = c.native.destination(args.output)
    manager, compiler = c.session.build_manager(root)
    for chinese in (True, False):
        seed = source(chinese)
        report = c.bench.report_header(paths, 120, "folio")
        report.update(checked=False, edits=[], manifests={}, build=build, experiment=variant, manager=compiler)
        name = "cjk" if chinese else "nested"
        try:
            c.exercise(root / name, paths, manager, report, seed, edits(seed, chinese))
            check(report, chinese)
            c.require(c.session.engines(twins, session)[1:] == (build, variant), "Changed toolchain")
            report["checked"] = True
        finally:
            c.bench.save_report(report, root / (name + ".json"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--twins", type=Path, default=Path("out/twins"))
    parser.add_argument("--session", type=Path, default=Path("out/session"))
    run(parser.parse_args())
