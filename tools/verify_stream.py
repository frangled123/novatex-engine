#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Real scanner continuations, allocation identities, Lua re-entry and error controls."""
from pathlib import Path
import signal
import subprocess
import tempfile
import time

if __package__:
    from . import build_stream as module, verify_arguments as prior, verify_lookup
else:
    import build_stream as module
    import verify_arguments as prior
    import verify_lookup

build, v, need, study = module.kernel, prior.v, prior.need, prior.trials
STREAM = dict(study.bench.BULK, NOVATEX_STREAM="1")
FIELDS = "read substitute execute call expand scan group delimited runs resume boundary guard special".split()
CROSS = br"""\documentclass{article}
\def\cut#1abab#2;{[#1/#2]}
\def\beginarg#1{\cut before#1ab}
\def\finish#1{\beginarg{#1}ab{end};}
\def\identity#1{#1}
\def\relay#1{\identity{start{#1}stop}}
\def\row{\cut aabab{one};\finish{two}\finish{}\relay{four}}
\def\word{old}
\begin{document}
\row\par
\def\pair#1{#1\directlua{
  token.set_macro("word","updated","global")
  tex.runtoks(function() tex.sprint(string.char(92).."row") end)
  texio.write_nl("log","STREAM-MARK "..token.get_macro("word"))
}#1}
\pair{\word}\par
\directlua{local t=token.get_next()
  texio.write_nl("log","STREAM-MARK "..t.id)
  token.put_next(t)}\row\par
\halign{#&#\cr\finish{a}&\relay{b}\cr}
\end{document}
"""
INTERRUPT = br"""\documentclass{article}
\begin{document}
\def\spin{\relax\spin}
\directlua{assert(io.open("ready","w")):close()}\spin
"""
ALIGN = br"""\documentclass{article}
\def\cells{left&right\cr}
\def\alignrows{\halign{##&##\cr\cells\cells}}
\begin{document}
\alignrows
\end{document}
"""


def decode(raw):
    line, = [line for line in raw.splitlines() if line.startswith(b"NVSTREAM ")]
    pairs = [field.split("=") for field in line.decode("ascii").split()[1:]]
    need([k for k, _ in pairs] == FIELDS, "Changed scanner counters")
    c = {k: int(n) for k, n in pairs}
    need(min(c.values()) >= 0 and c["read"] == sum(c[k] for k in FIELDS[1:8]) and
         min(c[k] for k in ("execute", "call", "expand", "scan", "substitute", "boundary")) > 0
         and c["resume"] <= c["runs"] <= c["group"] + c["delimited"], "Invalid scanner accounting")
    return c


def interrupt(exe, work, env):
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        cwd = Path(tmp)
        (cwd/"main.tex").write_bytes(INTERRUPT)
        with subprocess.Popen(v.common.command(exe), env=env, cwd=cwd, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
            try:
                deadline = time.monotonic()+60
                while not (cwd/"ready").exists():
                    need(time.monotonic() < deadline and proc.poll() is None, "No loop marker")
                    time.sleep(.02)
                proc.send_signal(signal.SIGINT)
                need(proc.wait(15) == 1 and not (cwd/"main.pdf").exists(), "Interrupt escaped")
            finally:
                if proc.poll() is None:
                    proc.kill()
        log = (cwd/"main.log").read_text()
        need("./main.tex:4: Interruption" in log, "Changed interruption location")
        return 4


def witness(live):
    lines = (live/"main.log").read_text().splitlines()
    return [*prior.old.witness(live), [s for s in lines if s.startswith(("SLOT-GLYPHS ", "STREAM-MARK "))]]


def run(args):
    twins, root = args.twins.resolve(), args.checkpoint.resolve()
    info = build.verify(twins, root, module)
    out = build.native.destination(args.output)
    tests = dict(cross=CROSS, align=ALIGN, edge=prior.EDGE, trace=prior.old.arena.old.TRACE, direct=prior.old.DIRECT,
                 stress=prior.old.arena.STRESS, shape=verify_lookup.SHAPE.encode())
    tests.update({k: (v.FIXTURES/f"cases/{k}.tex").read_bytes()
                  for k in ("core", "math", "lua", "refs", "drawing", "cjk")})
    report = dict(binary=info["binary"], stock=info["erased"], audit=info["audit"],
                  tests={}, faults=[], complete=False)
    exe = root/"checkpoint"
    with v.lab.lab(args, out) as (work, setup, trees):
        live, env = work/"current", trees.arms["B"]
        report["interrupt"] = [interrupt(setup["stock"], work, env), interrupt(exe, work, env | STREAM)]
        for fault in (*prior.old.arena.old.ERRORS, br"\def\m#1aba{#1}\def\f{\m longaa}\f\par"):
            src = b"\\documentclass{article}\n\\begin{document}\n"+fault+b"\n\\end{document}\n"
            context = None
            for option in (None, "1", "invalid"):
                with tempfile.TemporaryDirectory(dir=work) as tmp:
                    cwd = Path(tmp)
                    result = v.common.invoke(exe if option else setup["stock"], cwd,
                                             env | (STREAM if option else {}), src, option,
                                             key="NOVATEX_STREAM")
                    need(result.returncode == 1 and not (cwd/"main.pdf").exists(), "Expected scan error")
                    log = (cwd/"main.log").read_text()
                    start = log.index("./main.tex:3:")
                    actual = log[start:log.index("\n", log.index("l.3 ", start))]
                    context = context or actual
                    need(context == actual and (b"NovaTeX stream fallback" in result.stderr) ==
                         (option == "invalid"), "Different error context or fallback")
            report["faults"].append(context)
        for key, source in [*tests.items(), ("again", CROSS)]:
            files = {"main.tex": source}
            if key == "shape":
                warm, initial = v.measure(setup, trees, live, "main.tex", files)
                v.lab.reset(live)
            ref, stock = v.measure(setup, trees, live, "main.tex", files)
            marks = witness(live)
            if key == "shape":
                v.g.check_warmup(warm, ref)
                report["warmup"] = dict(pdf=initial["pdf_sha256"], proof=initial["evidence"],
                                        reads=[s["order"] for s in initial["samples"]],
                                        stable=[s["order"] for s in stock["samples"]])
                glyphs = [int(line.split()[1]) for line in marks[-1]]
                need(len(glyphs) >= 2 and 0 < glyphs[0] < glyphs[-1], "Lost glyph callback")
            v.lab.reset(live)
            counts = []

            def execute(command, folder, env, stem, inputs):
                sample, raw, end = v.study.execute(command, folder, env | STREAM, stem)
                need((b"NVSTREAM " in raw) == info["audit"] and b"NovaTeX " not in raw, "Unexpected mode")
                counts.append(decode(raw) if info["audit"] else None)
                return sample, raw, end

            _, row = v.measure(dict(setup, stock=exe, executor=execute), trees, live, "main.tex", files, ref=ref)
            need(row["bytes"] == "identical" and row["evidence"] == stock["evidence"] and
                 witness(live) == marks and len(counts) == stock["passes"],
                 f"Scanner drift {key} {row['bytes']} evidence={row['evidence'] == stock['evidence']}"
                 f" marks={witness(live) == marks}")
            if key == "cross":
                need(len(marks[-1]) == 2 and (not info["audit"] or
                     min(counts[0][k] for k in ("resume", "group", "delimited", "guard")) > 0),
                     "Missing continuation")
            if key == "align" and info["audit"]:
                need(counts[0]["special"] > 0, "Alignment must re-enter the original scanner")
            report["tests"][key] = dict(pdf=stock["pdf_sha256"], proof=stock["evidence"], marks=marks,
                                        passes=stock["passes"], counts=counts)
            v.lab.reset(live)
            study.f.study.save(out/"checks.json", report)
            print(key, len(counts), flush=True)
        need(report["tests"]["cross"] == report["tests"]["again"], "Leaked project state")
    need(build.verify(twins, root, module) == info, "Engine changed")
    report["complete"] = True
    study.f.study.save(out/"checks.json", report)


if __name__ == "__main__":
    p = v.lab.arguments()
    p.add_argument("--checkpoint", type=Path, required=True)
    run(p.parse_args())
