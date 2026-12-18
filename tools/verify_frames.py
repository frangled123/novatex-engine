#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Native token identity and work counts. Do not use audit times as gains."""
import json
from pathlib import Path
import tempfile

if __package__:
    from . import build_frames as build, verify_token_bodies as previous
else:
    import build_frames as build
    import verify_token_bodies as previous

v, need = previous.v, previous.need
COUNTS = ("calls arguments cold reuse install rejected suppressed guarded lost barriers retire "
          "template_values template_links rescans scanned copies allocations released parameter_frames "
          "list_reads requests hits expansion execution template_hits arg_install arg_reject "
          "shared groups interiors group_reads direct substitute scan_direct simple delivered main_direct").split()
MODES = ("F", "FS", "FD", "FSD")
EXERCISE = br"""\documentclass{article}
\def\pair#1ab#2;{[#2:#1:#2]}
\def\put#1{\pair #1aab{y{z}};}
\def\row{\put{a}\put{b}\put{c}}
\begin{document}
\newcount\n \n=0
\loop \advance\n by 1 \row\par \ifnum\n<40 \repeat
\end{document}
"""
TRACE = br"""\documentclass{article}
\def\dup#1{[#1/#1]}
\def\short#1aba#2;{\dup{#2}\dup{#1}}
\def\row{\dup{}\dup{{x}y}\short aaba{Z{q}};}
\def\deferred#1{\ifnum#1=0 \noexpand\relax\else\row\fi}
\long\def\paragraphs#1{#1}
\def\markid{\directlua{texio.write_nl("log","FRAME-ID "..token.create("row").id)}}
\begin{document}
\row\row\par\row\row\par\markid
\begingroup\catcode33=13 \def!{Active}\dup{!}\row\endgroup\markid
\halign{#&#\cr\row&\dup{T}\cr}
\paragraphs{First\par Next}\par
\typeout{FRAME-START}
\tracingmacros=1 \tracingcommands=2
\def\emit#1{\expandafter\dup\expandafter{\number#1}}
\deferred{0}\deferred{1}\emit{7}\let\alias\dup\alias{four}
\tracingcommands=0 \tracingmacros=0
\typeout{FRAME-STOP}
\markid
\end{document}
"""
ERRORS = (
    br"\def\m#1{#1}\def\f{\m{start\par stop}}\f",
    br"\def\m#1end{#1}\def\f{\m{a}en}\f}",
    br"\def\m abc#1{#1}\def\f{\m abd{T}}\f",
)


def decode(raw, observe=False):
    line, = [s for s in raw.splitlines() if s.startswith(b"NVFRAME ")]
    fields = [s.split("=") for s in line.decode("ascii").split()[1:]]
    need([k for k, _ in fields] == COUNTS, "Changed frame report")
    c = {k: int(v) for k, v in fields}
    need(min(c.values()) >= 0 and c["calls"] > 0 and c["arguments"] <= c["calls"] and
         c["calls"] == sum(c[k] for k in ("cold", "reuse", "install", "suppressed", "guarded")) and
         c["install"] >= c["rejected"] and c["requests"] >= c["hits"] and
         c["barriers"] >= c["retire"] and c["arg_install"] >= c["arg_reject"] and
         c["arg_install"] + c["shared"] <= c["parameter_frames"] and
         c["interiors"] <= c["copies"] and c["groups"] <= c["arguments"] * 9 and
         c["main_direct"] <= c["delivered"] <= c["expansion"] and c["simple"] <= c["reuse"] and
         c["hits"] >= c["direct"] >= c["substitute"]+c["scan_direct"]+c["simple"]+c["delivered"],
         "Unbalanced frame counts")
    if observe:
        need(c["calls"] == c["guarded"] and not c["hits"], "Observer performed a fetch")
        return c
    span = previous.decode(raw)
    need(all(span[k] == c[k] for k in ("hits", "calls", "reuse", "requests")) and
         c["install"] - c["rejected"] == span["bodies"] and c["retire"] == span["invalidations"],
         "Detached frame report")
    return dict(c, loaded=span["loaded"])


def exercise(work, setup, trees, engine, source=EXERCISE):
    def trace():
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
    evidence = {}
    for arm in ("observe", *MODES):
        counts = evidence[arm] = []
        def execute(command, folder, env, stem, inputs):
            flags = {previous.FLAG: "1", "NOVATEX_FRAME_OBSERVE": str(int(arm == "observe")),
                     "NOVATEX_FRAME_MODE": "F" if arm == "observe" else arm}
            sample, raw, end = v.study.execute(command, folder, env | flags, stem)
            counts.append(decode(raw, arm == "observe"))
            return sample, raw, end
        _, row = v.measure(dict(setup, stock=engine, executor=execute), trees, live, "main.tex", files, ref=ref)
        need(trace() == expected and stock["evidence"] == row["evidence"] and row["bytes"] == "identical" and
             len(counts) == stock["passes"], "Frame execution drift")
        v.lab.reset(live)
    check_work(evidence)
    return evidence


def check_work(evidence):
    for arm, runs in evidence.items():
        need(len(runs) == len(evidence["observe"]) > 0, "Incomplete frame trace")
        for before, after in zip(evidence["observe"], runs):
            need(all(before[k] == after[k] for k in ("calls", "arguments", "expansion", "execution",
                                                    "scanned", "parameter_frames")) and
                 all(before[k] == after[k] + 2*after["groups"] for k in ("allocations", "released", "copies")) and
                 before["list_reads"] == after["list_reads"] + after["hits"], "Lost or duplicated work")
            need(all(bool(after[k]) == ("S" in arm) for k in ("template_hits", "groups", "shared")),
                 "Unexercised scanner or disabled path ran")
            need(all(bool(after[k]) == ("D" in arm) for k in (
                "direct", "substitute", "scan_direct", "simple", "delivered", "main_direct")),
                "Unexercised dispatcher or disabled path ran")


def errors(work, setup, trees, engine):
    result = []
    for fault in ERRORS:
        src = b"\\documentclass{article}\n\\begin{document}\n"+fault+b"\n\\end{document}\n"
        expected = None
        for mode in (None, *MODES, "invalid"):
            with tempfile.TemporaryDirectory(dir=work) as tmp:
                cwd = Path(tmp)
                env = trees.arms["B"] if mode is None else dict(trees.arms["B"], NOVATEX_FRAME_MODE=mode)
                p = v.common.invoke(engine if mode else setup["stock"], cwd, env, src,
                                    "1" if mode else None, key=previous.FLAG)
                need(p.returncode == 1 and not (cwd/"main.pdf").exists(), "Lost scan error")
                log = (cwd/"main.log").read_text()
                at = log.index("./main.tex:3:")
                context = log[at:log.index("\n", log.index("l.3 ", at))]
                expected = expected or context
                need(context == expected, "Changed scan error trace")
                if mode in MODES:
                    decode(p.stderr)
                elif mode:
                    need(b"NovaTeX span fallback" in p.stderr and b"NVFRAME " not in p.stderr, "Invalid mode")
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
            report["exercise"] = exercise(work, setup, trees, directory/"checkpoint")
            report["trace"] = exercise(work, setup, trees, directory/"checkpoint", TRACE)
            report["errors"] = errors(work, setup, trees, directory/"checkpoint")
            print("Lua IDs, command and macro traces matched", report["errors"], flush=True)
        need(info == build.verify(args.twins.resolve(), directory), "Changed build")
        report["complete"] = True
    finally:
        (out/"frames.json").write_text(json.dumps(report))


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.add_argument("--checkpoint", type=Path, required=True)
    run(parser.parse_args())
