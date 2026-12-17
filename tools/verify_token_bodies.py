#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Audit native contiguous macro execution against the same O2 reference."""
import json
from pathlib import Path
import tempfile

if __package__:
    from . import verify_checkpoint as verify
else:
    import verify_checkpoint as verify

v, g, need = verify.v, verify.g, verify.need
FLAG = "NOVATEX_TOKEN_BODIES"
LUA = br"""\documentclass{article}
\newcount\stage \stage=11
\def\marker{Old}\def\view#1:#2;{#2/#1/\marker}
\begin{document}
\view 1:2; \begingroup\def\marker{Inside}\view {x:y}:3;\endgroup\view 3:2;
\directlua{
 local id = token.create("marker").id
 assert(type(id)=="number")
 texio.write_nl("log","BODY-ID "..id)
 token.set_macro("marker","Replaced","global")
 luatexbase.add_to_callback("pre_linebreak_filter",function(h)
  texio.write_nl("log","BODY-CALL "..token.get_macro("marker"))
  return h end,"spans")}
\view a:b; \the\stage\par
\catcode33=13 \def!{Active}\view !:!;\par
\def\marker{Fourth}\view z:w;
\end{document}
"""


def decode(raw):
    need(b"NovaTeX span fallback" not in raw, "Silent fallback")
    line, = [s for s in raw.splitlines() if s.startswith(b"NVSPAN ")]
    hit, calls, reuse, loaded, requests, invalidations, bodies = map(int, line.split()[1:])
    need(0 < hit <= requests and 0 < reuse <= calls and 0 < bodies <= calls-reuse and
         invalidations and loaded >= bodies, "Unaccounted token reads")
    return dict(hits=hit, calls=calls, reuse=reuse, loaded=loaded, requests=requests,
                invalidations=invalidations, bodies=bodies, old_reads=requests-hit+loaded)


def audit(work, setup, trees, engine, report, parse=decode):
    live = work/"project"
    fixtures = v.check_tokens.FIXTURE
    cases = [("order", (fixtures/"order.tex").read_bytes()), ("nested", v.NESTED), ("mutation", LUA),
             ("dispatch", (fixtures/"dispatch.tex").read_bytes()),
             ("core", (v.FIXTURES/"cases/core.tex").read_bytes())]
    for key, src in cases:
        files = {"main.tex": src}
        def witness():
            text = (live/"main.log").read_text()
            if key == "order":
                return v.check_tokens.expansion(text)
            if key == "mutation":
                marks = [s for s in text.splitlines() if s.startswith("BODY-")]
                need(marks and marks[0].startswith("BODY-ID ") and any(
                    "BODY-CALL Replaced" in s for s in marks), "Lost Lua token identity or callback")
                return marks
        reference, row = v.measure(setup, trees, live, "main.tex", files)
        expected = witness()
        v.lab.reset(live)
        counts = []
        def execute(command, folder, env, stem, inputs):
            sample, raw, end = v.study.execute(command, folder, env | {FLAG: "1"}, stem)
            counts.append(parse(raw))
            return sample, raw, end
        _, other = v.measure(dict(setup, stock=engine, executor=execute), trees, live,
                             "main.tex", files, ref=reference)
        need(witness() == expected and row["evidence"] == other["evidence"] and
             other["bytes"] == "identical", "Macro execution differed")
        print(key, other["bytes"], counts, flush=True)
        report[key] = dict(counts=counts, **v.summary(other))
        v.lab.reset(live)
    source = (fixtures/"error.tex").read_bytes()
    expected = None
    for flag in (None, "0", "1", "invalid"):
        with tempfile.TemporaryDirectory(dir=work) as folder:
            cwd = Path(folder)
            p = v.common.invoke(setup["stock"] if flag is None else engine, cwd, trees.arms["B"],
                                source, flag, key=FLAG)
            need(p.returncode == 1 and not (cwd/"main.pdf").exists(), "Error produced output")
            actual = v.check_tokens.context((cwd/"main.log").read_text(), source)
            expected = expected or actual
            need(expected == actual, "Macro error changed")
            if flag == "1":
                parse(p.stderr)
            else:
                need(b"NVSPAN " not in p.stderr and b"NVRUN " not in p.stderr and
                     (b"NovaTeX span fallback" in p.stderr) == (flag == "invalid"), "Bad switch")
    print("Nested line 9 error, disabled and invalid switches", flush=True)


def run(args):
    directory = args.checkpoint.resolve()
    build = verify.build.verify(args.twins.resolve(), directory)
    need(build["audit"], "Use the audit executable")
    out = verify.build.native.destination(args.output)
    report = {"build": build, "complete": False}
    try:
        with v.lab.lab(args, out) as (root, setup, trees):
            audit(root, setup, trees, directory/"checkpoint", report)
        report["complete"] = True
    finally:
        (out/"bodies.json").write_text(json.dumps(report))


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.add_argument("--checkpoint", type=Path, required=True)
    run(parser.parse_args())
