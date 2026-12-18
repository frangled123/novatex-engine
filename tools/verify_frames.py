#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Native token identity and work counts. Do not use audit times as gains."""
import json
from pathlib import Path

if __package__:
    from . import build_frames as build, verify_token_bodies as previous
else:
    import build_frames as build
    import verify_token_bodies as previous

v, need = previous.v, previous.need
COUNTS = ("calls arguments cold reuse install rejected suppressed guarded lost barriers retire "
          "template_values template_links rescans scanned copies allocations released parameter_frames "
          "list_reads requests hits expansion execution").split()
EXERCISE = br"""\documentclass{article}
\def\pair#1ab#2;{[#2:#1:#2]}
\def\put#1{\pair #1aab{y{z}};}
\def\row{\put{a}\put{b}\put{c}}
\begin{document}
\newcount\n \n=0
\loop \advance\n by 1 \row\par \ifnum\n<40 \repeat
\end{document}
"""


def decode(raw, observe=False):
    line, = [s for s in raw.splitlines() if s.startswith(b"NVFRAME ")]
    fields = [s.split("=") for s in line.decode("ascii").split()[1:]]
    need([k for k, _ in fields] == COUNTS, "Changed frame report")
    c = {k: int(v) for k, v in fields}
    need(min(c.values()) >= 0 and c["calls"] > 0 and c["arguments"] <= c["calls"] and
         c["calls"] == sum(c[k] for k in ("cold", "reuse", "install", "suppressed", "guarded")) and
         c["install"] >= c["rejected"] and c["requests"] >= c["hits"] and
         c["barriers"] >= c["retire"], "Unbalanced frame counts")
    if observe:
        need(c["calls"] == c["guarded"] and not c["hits"], "Observer performed a fetch")
        return c
    span = previous.decode(raw)
    need(all(span[k] == c[k] for k in ("hits", "calls", "reuse", "requests")) and
         c["install"] - c["rejected"] == span["bodies"] and c["retire"] == span["invalidations"],
         "Detached frame report")
    return dict(c, loaded=span["loaded"])


def exercise(work, setup, trees, engine, source=EXERCISE):
    live, files = work/"project", {"main.tex": source}
    ref, stock = v.measure(setup, trees, live, "main.tex", files)
    v.lab.reset(live)
    evidence = {}
    for arm in ("observe", "frames"):
        counts = evidence[arm] = []
        def execute(command, folder, env, stem, inputs):
            flags = {previous.FLAG: "1", "NOVATEX_FRAME_OBSERVE": str(int(arm == "observe"))}
            sample, raw, end = v.study.execute(command, folder, env | flags, stem)
            counts.append(decode(raw, arm == "observe"))
            return sample, raw, end
        _, row = v.measure(dict(setup, stock=engine, executor=execute), trees, live, "main.tex", files, ref=ref)
        need(stock["evidence"] == row["evidence"] and row["bytes"] == "identical" and
             len(counts) == stock["passes"], "Frame execution drift")
        v.lab.reset(live)
    for before, after in zip(*evidence.values()):
        need(all(before[k] == after[k] for k in ("calls", "arguments", "expansion", "execution",
                                                "allocations", "released", "parameter_frames")) and
             before["list_reads"] == after["list_reads"] + after["hits"], "Lost or duplicated work")
    return evidence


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
        need(info == build.verify(args.twins.resolve(), directory), "Changed build")
        report["complete"] = True
    finally:
        (out/"frames.json").write_text(json.dumps(report))


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.add_argument("--checkpoint", type=Path, required=True)
    run(parser.parse_args())
