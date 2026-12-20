#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Bind scanner controls to live token numbers, error contexts and PDFs."""
import json
from pathlib import Path
import tempfile

if __package__:
    from . import build_arguments as module, verify_fused24 as old, kernel_trials as trials
else:
    import build_arguments as module
    import verify_fused24 as old
    import kernel_trials as trials

build, v, need = module.kernel, old.v, old.need
PACKET = dict(trials.bench.BULK, NOVATEX_ARGUMENTS="1")
FUSED = trials.f.study.flags("NLUF")
ONCE = dict(FUSED, NOVATEX_ARGUMENTS="once")
EDGE = br"""\documentclass{article}
\protected\def\pair#1#2{[#2#1]}
\def\del#1;#2;{(#1:#2)}
\def\run{\pair {{a{b}}}{}\pair Z{m}\del abc;def;\del ;;}
\def\limit{\pair {012345678901234567890123456789012345678901234567}
{0123456789012345678901234567890123456789012345678}}
\def\jump#1{\pair{#1}\run}
\def\marker{\directlua{texio.write_nl("log","ARENA-ID "..token.create("pair").id)}}
\begin{document}
\marker\run
\begingroup\def\pair#1#2{\ifx#1Z Y\else N\fi}\pair Z1\endgroup
\begingroup\catcode33=13 \def!{active}\def\bang{\pair !{!}}\bang\endgroup
\edef\protectedcopy{\pair{P}{Q}}\protectedcopy
\setbox1=\hbox{\limit}\jump{end}\marker
\end{document}
"""


def decode(raw, mode):
    need(b"NovaTeX " not in raw, "Unexpected fallback")
    line, = [r for r in raw.splitlines() if r.startswith(b"NVARG ")]
    values = list(map(int, line.split()[1:]))
    singles, groups, delimited, copied, refusals, retries, direct = values
    need(min(values) >= 0, "Invalid counters")
    if mode == "packet":
        need(singles and groups and copied >= singles and refusals and not (retries or direct),
             "No stable argument")
    else:
        need(not any(values[:5]) and (retries > 0 and not direct if mode == "fused" else
             direct > 0 and not retries), "Unexpected repeat")
        old.decode(raw)
    return values


def run(args):
    twins, root = args.twins.resolve(), args.checkpoint.resolve()
    version = build.verify(twins, root, module)
    out = build.native.destination(args.output)
    rows = dict(binary=version["binary"], stock=version["erased"], tests={}, faults=[], complete=False)
    cases = {"edge": EDGE, "direct": old.DIRECT, "stress": old.arena.STRESS, "trace": old.arena.old.TRACE}
    cases.update({k: (v.FIXTURES/f"cases/{k}.tex").read_bytes() for k in ("math", "lua", "drawing", "cjk")})
    with v.lab.lab(args, out) as (work, setup, trees):
        live = work/"current"
        for name, source in cases.items():
            files = {"main.tex": source}
            ref, stock = v.measure(setup, trees, live, "main.tex", files)
            marks = old.witness(live)
            v.lab.reset(live)
            control = rows["tests"][name] = dict(pdf=stock["pdf_sha256"], proof=stock["evidence"],
                                                marks=marks, passes=stock["passes"], modes={})
            modes = {"packet": PACKET}
            if name in ("edge", "direct", "stress", "drawing"):
                modes.update(fused=FUSED, once=ONCE)
            for mode, flags in modes.items():
                counts = []

                def execute(command, folder, env, stem, inputs):
                    sample, raw, end = v.study.execute(command, folder, env | flags, stem)
                    need((b"NVARG " in raw) == version["audit"] and b"NovaTeX " not in raw, "Selection drift")
                    counts.append(decode(raw, mode) if version["audit"] else None)
                    return sample, raw, end

                _, row = v.measure(dict(setup, stock=root/"checkpoint", executor=execute),
                                   trees, live, "main.tex", files, ref=ref)
                need(row["bytes"] == "identical" and row["evidence"] == stock["evidence"] and
                     old.witness(live) == marks and len(counts) == stock["passes"], "Scanner drift "+name)
                if name in ("edge", "stress") and mode == "packet" and version["audit"]:
                    need(counts[0][2] > 0, "Missed delimiter")
                control["modes"][mode] = counts
                print(name, mode, counts[0], flush=True)
                trials.f.study.save(out/"arguments.json", rows)
                v.lab.reset(live)
        for fault in old.arena.old.ERRORS:
            src = b"\\documentclass{article}\n\\begin{document}\n"+fault+b"\n\\end{document}\n"
            context = None
            for option in (None, "1", "invalid"):
                with tempfile.TemporaryDirectory(dir=work) as tmp:
                    cwd = Path(tmp)
                    result = v.common.invoke(root/"checkpoint" if option else setup["stock"], cwd,
                                             trees.arms["B"], src, option, key="NOVATEX_ARGUMENTS")
                    need(result.returncode == 1 and not (cwd/"main.pdf").exists(), "Expected scan error")
                    log = (cwd/"main.log").read_text()
                    start = log.index("./main.tex:3:")
                    actual = log[start:log.index("\n", log.index("l.3 ", start))]
                    context = context or actual
                    need(context == actual and (b"NovaTeX arguments fallback" in result.stderr) ==
                         (option == "invalid"), "Different error location or fallback")
            rows["faults"].append(context)
    need(build.verify(twins, root, module) == version, "Build changed")
    rows["complete"] = True
    (out/"arguments.json").write_text(json.dumps(rows, indent=1)+"\n")


if __name__ == "__main__":
    p = v.lab.arguments()
    p.add_argument("--checkpoint", type=Path, required=True)
    run(p.parse_args())
