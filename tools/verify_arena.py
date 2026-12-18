#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Differential tests for the native single-store scanner and parameter lifetime."""
import json
from pathlib import Path
import tempfile

if __package__:
    from . import build_arena as build, verify_frames as old
else:
    import build_arena as build
    import verify_frames as old

v, previous, need = old.v, old.previous, old.need
COUNTS = ("calls guarded simple templated template_values template_links rewinds scanned copies "
          "groups delimited interior linear probed refused published reclaimed recycled peak "
          "live_slots attempted reads contiguous ordinary parameters substitutions scan_take main_take "
          "execute control capacity").split()
STRESS = br"""\documentclass{article}
\newcount\depth \newcount\trips
\def\take#1;#2;{#1#2#1}
\def\splice{\take left;right;\take ;;}
\def\walk#1{\ifnum\depth>0 \advance\depth by-1 \walk{#1}\else #1#1\fi}
\def\bang#1aba#2;{\take #2;#1;}
\def\reuse{\bang aaba{B{C}};\splice}
\def\switch#1{#1\global\def\name{B}#1}
\def\marker{\directlua{texio.write_nl("log","ARENA-ID "..token.create("reuse").id)}}
\begin{document}
\def\name{A}\switch{\name}\name
\begingroup\let\saved\reuse \def\reuse{X}\saved\reuse\endgroup
\marker \depth=24 \walk{N}\par
\loop \advance\trips by 1
\setbox0=\hbox{\reuse\begingroup\def\name{C}\name\endgroup\name}
\ifnum\trips<4096 \repeat
\marker \reuse\par
\end{document}
"""


def decode(raw):
    line, = [s for s in raw.splitlines() if s.startswith(b"NVARENA ")]
    fields = [s.split("=") for s in line.decode("ascii").split()[1:]]
    need([k for k, _ in fields] == COUNTS, "Changed arena report")
    c = {k: int(value) for k, value in fields}
    common, = [s for s in raw.splitlines() if s.startswith(b"NVSPAN ")]
    need(b"NovaTeX span fallback" not in raw and
         list(map(int, common.split()[1:])) == [c["reads"], c["calls"]] and
         min(c.values()) >= 0 and c["calls"] == c["guarded"] + c["simple"] + c["templated"] and
         c["published"] == c["reclaimed"] + c["live_slots"] and
         c["live_slots"] <= c["peak"] <= min(c["capacity"], c["published"]) and
         c["reclaimed"] <= c["recycled"] <= c["copies"] and
         c["linear"] <= c["interior"] <= min(c["probed"], c["copies"]) and
         c["attempted"] >= c["reads"] >= max(c["contiguous"], c["substitutions"] + c["scan_take"] + c["main_take"]) and
         c["substitutions"] <= c["parameters"], "Unbalanced arena execution")
    return c


def exercise(work, setup, trees, engine, source):
    def trace():
        if source == STRESS:
            marks = [s for s in (live/"main.log").read_text().splitlines() if s.startswith("ARENA-ID ")]
            need(len(marks) == 2, "Missing allocation evidence")
            return marks
        if b"FRAME-START" in source:
            log = (live/"main.log").read_text()
            marks = [s for s in log.splitlines() if s.startswith("FRAME-ID ")]
            sequence = log[log.index("FRAME-START\n"):log.index("FRAME-STOP\n")]
            need(len(marks) == 3 and r"\deferred" in sequence and r"\ifnum" in sequence and
                 r"\expandafter" in sequence, "Missing Lua or dispatch witness")
            return marks, sequence
    live, files = work/"project", {"main.tex": source}
    ref, stock = v.measure(setup, trees, live, "main.tex", files)
    expected = trace()
    v.lab.reset(live)
    counts = []

    def execute(command, folder, env, stem, inputs):
        sample, raw, end = v.study.execute(command, folder, env | {previous.FLAG: "1"}, stem)
        counts.append(decode(raw))
        return sample, raw, end

    for executor in (None, execute):
        _, row = v.measure(dict(setup, stock=engine, executor=executor), trees, live, "main.tex", files, ref=ref)
        need(trace() == expected and stock["evidence"] == row["evidence"] and
             row["bytes"] == "identical", "Arena execution drift")
        v.lab.reset(live)
    for c in counts:
        need(min(c[k] for k in ("calls", "groups", "published", "simple", "parameters", "main_take",
                                "scan_take", "execute", "ordinary", "substitutions", "refused")) > 0 and
             c["control"] == 1, "Missing arena path")
        if source == STRESS:
            need(c["delimited"] >= 4096 and c["rewinds"] >= 4096 and c["reclaimed"] > 4096 and
                 c["peak"] >= 24, "Missing overlap, recycling or recursion")
    need(len(counts) == stock["passes"], "Missing pass")
    return dict(counts=counts, witness=expected, evidence=stock["evidence"])


def errors(work, setup, trees, engine):
    result = []
    for fault in old.ERRORS:
        src = b"\\documentclass{article}\n\\begin{document}\n"+fault+b"\n\\end{document}\n"
        expected = None
        for mode in (None, "1", "invalid"):
            with tempfile.TemporaryDirectory(dir=work) as tmp:
                cwd = Path(tmp)
                env = trees.arms["B"] if mode is None else trees.arms["B"]
                p = v.common.invoke(engine if mode else setup["stock"], cwd, env, src,
                                    mode, key=previous.FLAG)
                need(p.returncode == 1 and not (cwd/"main.pdf").exists(), "Lost scan error")
                log = (cwd/"main.log").read_text()
                at = log.index("./main.tex:3:")
                context = log[at:log.index("\n", log.index("l.3 ", at))]
                expected = expected or context
                need(context == expected, "Changed scan error trace")
                if mode == '1':
                    decode(p.stderr)
                elif mode:
                    need(b"NovaTeX span fallback" in p.stderr and b"NVARENA " not in p.stderr, "Invalid mode")
        result.append(expected.splitlines()[0])
    return result


def run(args):
    directory = args.checkpoint.resolve()
    info = build.verify(args.twins.resolve(), directory)
    need(info["audit"], "Use the audit build")
    out = build.native.destination(args.output)
    report = dict(build=info, complete=False)
    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            previous.audit(work, setup, trees, directory/"checkpoint", report, parse=decode)
            if args.frames:
                frames = args.frames.resolve()
                baseline = build.old.verify(args.twins.resolve(), frames)
                need(baseline["audit"] and baseline["inputs"]["reference"] == info["inputs"]["reference"],
                     "Wrong mirror baseline")
                compare = report["previous"] = dict(build=baseline)
                previous.audit(work, setup, trees, frames/"checkpoint", compare, parse=old.decode)
                for case in ("order", "nested", "mutation", "dispatch", "core"):
                    need(all(compare[case][k] == report[case][k] for k in
                             ("passes", "revision", "evidence", "bytes", "pages")),
                         "Mismatched mirror proof")
                    for x, y in zip(compare[case]["counts"], report[case]["counts"]):
                        need(x["calls"] == y["calls"] and x["parameter_frames"] == y["parameters"] and
                             x["barriers"] > 0 and x["loaded"] > 0, "Different mirror work")
            for key, src in (("exercise", old.EXERCISE), ("stress", STRESS)):
                report[key] = exercise(work, setup, trees, directory/"checkpoint", src)
            report["trace"] = exercise(work, setup, trees, directory/"checkpoint", old.TRACE)
            report["errors"] = errors(work, setup, trees, directory/"checkpoint")
            print("Lua IDs, command and macro traces matched", report["errors"], flush=True)
        need(info == build.verify(args.twins.resolve(), directory), "Changed build")
        report["complete"] = True
    finally:
        (out/"arena.json").write_text(json.dumps(report))


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--frames", type=Path)
    run(parser.parse_args())
