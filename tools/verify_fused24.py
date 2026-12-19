#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Differential checks for immediate argument binding and live macro dispatch."""
import json
from pathlib import Path
import subprocess
import tempfile

if __package__:
    from . import build_native24 as build, verify_arena as arena
else:
    import build_native24 as build
    import verify_arena as arena

v, need = build.boot.v, build.need
DIRECT = br"""\documentclass{article}
\def\pair#1#2{#2#1#2}\def\raw{\pair 47\pair xy\pair 2Z}
\def\change{\pair ab\def\pair##1##2{##1}\pair ab}
\def\via#1{\pair #1x}
\begin{document}
\newcount\trips
\loop\advance\trips by 1 \setbox0=\hbox{\raw\via{f}}\ifnum\trips<1024 \repeat
\raw\begingroup\change\endgroup\raw
\begingroup\catcode33=13 \def!{\pair ab}\def\again{!}\again\endgroup
\directlua{token.set_macro("raw","Next","global")
  luatexbase.add_to_callback("pre_linebreak_filter",function(h)
    assert(node.type(h.id)) return h end,"mutate")}
\raw\via{z}
\end{document}
"""


def decode(raw):
    line, = [s for s in raw.splitlines() if s.startswith(b"NVFUSED ")]
    simple, bound, words, slow, taken, adjacent = map(int, line.split()[1:])
    need(min(simple, bound, slow, taken) > 0 and bound <= words <= 9*bound and
         0 <= adjacent <= taken + slow + simple + bound and b"NovaTeX fused fallback" not in raw,
         "Invalid macro accounting")
    return [simple, bound, words, slow, taken, adjacent]


def witness(live):
    lines = (live/"main.log").read_text().splitlines()
    fragment = lines[lines.index("FRAME-START"):lines.index("FRAME-STOP")] if "FRAME-START" in lines else []
    ids = [s for s in lines if s.startswith(("FRAME-ID ", "ARENA-ID "))]
    return ids, build.boot.digest("\n".join(fragment).encode())


def run(args):
    twins, directory = args.twins.resolve(), args.checkpoint.resolve()
    version = build.verify(twins, directory)
    out, exe = build.native.destination(args.output), directory/"checkpoint"
    report = dict(binary=version["binary"], inputs={}, errors=[])
    with v.lab.lab(args, out) as (work, setup, trees):
        live = work/"current"
        for key, source in [("direct", DIRECT), ("trace", arena.old.TRACE), ("stress", arena.STRESS)]:
            files = {"main.tex": source}
            ref, stock = v.measure(setup, trees, live, "main.tex", files)
            marks = witness(live)
            need(len(marks[0]) == {"direct": 0, "trace": 3, "stress": 2}[key], "Missing token witness")
            v.lab.reset(live)
            def execute(command, folder, env, stem, inputs):
                sample, raw, end = v.study.execute(command, folder, dict(env, NOVATEX_FUSED="1"), stem)
                sample["fused"] = decode(raw) if version["audit"] else None
                need((b"NVFUSED " in raw) == version["audit"] and b"NovaTeX fused fallback" not in raw,
                     "Probe or fallback mismatch")
                if key == "direct" and version["audit"]:
                    need(sample["fused"][1] >= 3072, "No direct argument path")
                return sample, raw, end
            _, row = v.measure(dict(setup, stock=exe, executor=execute), trees, live, "main.tex", files, ref=ref)
            need(witness(live) == marks and row["bytes"] == "identical" and
                 row["evidence"] == stock["evidence"], "Macro drift "+key)
            report["inputs"][key] = [row["evidence"], marks, [s["fused"] for s in row["samples"]]]
            print(key, row["bytes"], report["inputs"][key][-1], flush=True)
            v.lab.reset(live)
        env = trees.arms["B"]
        for fault in arena.old.ERRORS:
            src = b"\\documentclass{article}\n\\begin{document}\n"+fault+b"\n\\end{document}\n"
            expected = None
            for mode in (None, "1", "invalid"):
                with tempfile.TemporaryDirectory(dir=work) as tmp:
                    cwd = Path(tmp)
                    p = v.common.invoke(exe if mode else setup["stock"], cwd, env, src,
                                        mode, key="NOVATEX_FUSED")
                    need(p.returncode == 1 and not (cwd/"main.pdf").exists(), "Missing scan error")
                    text = (cwd/"main.log").read_text()
                    at = text.index("./main.tex:3:")
                    context = text[at:text.index("\n", text.index("l.3 ", at))]
                    expected = expected or context
                    need(context == expected and (b"NovaTeX fused fallback" in p.stderr) == (mode == "invalid"),
                         "Changed scan diagnostics")
            report["errors"].append(expected)
        live.mkdir()
        (live/"main.tex").write_bytes(br"\documentclass{article}\begin{document}"
                                      br"\immediate\write16{FUSED-CANCEL}\def\a{\a}\a")
        with subprocess.Popen(v.common.command(exe), cwd=live, env=dict(env, NOVATEX_FUSED="1"),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT) as child:
            try:
                child.communicate(timeout=6)
                raise ValueError("Job ended before cancellation")
            except subprocess.TimeoutExpired:
                child.kill()
                raw, _ = child.communicate(timeout=5)
                need(child.returncode < 0 and b"FUSED-CANCEL" in raw, "Did not reach the loop")
                report["cancel"] = child.returncode
    (out/"fused.json").write_text(json.dumps(report, indent=1)+"\n")


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.add_argument("--checkpoint", type=Path, required=True)
    run(parser.parse_args())
