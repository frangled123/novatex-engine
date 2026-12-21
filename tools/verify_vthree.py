#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the real V3 matcher, Lua-visible IDs, error exits and both publication paths."""
from pathlib import Path
import tempfile

if __package__:
    from . import build_vthree as build, verify_stream as old
else:
    import build_vthree as build
    import verify_stream as old

v, need, study = old.v, old.need, old.study
STORE_FIELDS = ("level calls guard fresh recycled pushed popped owned released blocks adjacent "
                "grows reserves reserve_failed logical physical slot_bytes peak_slots high_id").split()
PLAN_FIELDS = ("cold hits built rejected negative evicted invalidated stale simple zero general "
               "protected_defs pattern_words body_words segments partial plain control brace slot "
               "unusual cpu_ticks ticks_per_sec table_bytes").split()
RUN_FIELDS = ("read planned decoded folded slot_reads scanned grouped delimited emitted called "
              "expanded resumed boundary unsafe special align outer changed chain longest").split()
REUSE = br"""\documentclass{article}
\def\redirect{A}\let\stable\redirect
\protected\def\protectedword#1{\stable #1}
\def\repeatcall#1{\redirect\redirect\redirect\protectedword{#1}\par}
\def\too """ + b"z"*150 + br"""#1{#1}
\def\invoke{\too """ + b"z"*150 + br"""{end}}
\begin{document}
\newcount\turn
\loop\begingroup
  \def\redirect{local}\repeatcall{old}
  \def\redirect{changed}\repeatcall{new}
  \global\let\survivor\redirect\endgroup
  \repeatcall{\survivor}
  \advance\turn1\ifnum\turn<5\repeat
\directlua{token.set_macro("redirect","Lua","global")}
\repeatcall{after}\invoke\invoke\invoke
\end{document}
"""
LIFE = br"""\documentclass{article}
\def\current{outer}\let\saved\current
\def\observer{\current\saved}
\def\record{\directlua{texio.write_nl("log","ARENA-ID "..token.create("observer").id)}}
\long\def\discard#1#2aba#3;{#1#3}
\begin{document}
\record\observer
\newcount\rounds
\loop\begingroup\def\current{local}\observer\observer
\global\def\persist{kept}\let\current\persist\observer\par\endgroup
\advance\rounds1\ifnum\rounds<12\repeat
\observer\persist\record
\directlua{token.set_macro("current","rewritten","global")}
\observer\record
\discard{held}{""" + (b"x"*180+b"%\n")*1900 + br"""}aba{end};\record
\end{document}
"""


def decode(raw, tag):
    line, = [s for s in raw.splitlines() if s.startswith(tag+b" ")]
    pairs = [p.split("=") for p in line.decode().split()[1:]]
    out = {k: int(n) for k, n in pairs}
    need(len(out) == len(pairs) and min(out.values()) >= 0, "Invalid V3 counters")
    return out


def counts(raw, level):
    c = decode(raw, b"NVSTORE")
    need(list(c) == STORE_FIELDS and c["level"] == build.LEVELS.index(level)+1 and
         c["calls"] and 0 < c["peak_slots"] <= c["pushed"] and
         8*c["peak_slots"] <= c["slot_bytes"] and
         c["pushed"] == c["popped"] > 0 and c["owned"] == c["released"] > 0 and
         c["fresh"] + c["recycled"] == c["owned"] + 2*c["blocks"] and
         c["adjacent"] <= c["fresh"] + c["recycled"] and
         c["physical"] >= c["logical"] > 8*c["high_id"] and
         c["grows"] >= c["reserves"] + c["reserve_failed"], "Unbalanced token store")
    if level != "store":
        p = decode(raw, b"NVPLAN")
        need(list(p) == PLAN_FIELDS and p["ticks_per_sec"] and p["table_bytes"] == 360448 and
             sum(p[k] for k in PLAN_FIELDS[:5]) == c["calls"] and
             p["built"] + p["hits"] == p["simple"] + p["zero"] + p["general"] and
             p["body_words"] == sum(p[k] for k in ("plain", "control", "brace", "slot", "unusual")) and
             0 < p["segments"] <= 8*p["built"] and p["partial"] <= p["built"] and
             0 < p["hits"] and p["evicted"] + p["stale"] <= p["cold"], "Invalid definition plans")
        c["plan"] = p
    if level == "run":
        r = decode(raw, b"NVRUN")
        need(list(r) == RUN_FIELDS and r["read"] == r["planned"] + r["decoded"] ==
             sum(r[k] for k in RUN_FIELDS[4:12]) and
             0 < r["folded"] <= min(r["planned"], r["grouped"] + r["delimited"]) and
             0 < r["longest"] <= r["emitted"] + r["called"] + r["expanded"] and
             r["emitted"] <= r["chain"] and r["decoded"] and r["boundary"] and not r["changed"],
             "Invalid V3 execution counts")
        c["run"] = r
    return c


def faults(work, stock, exe, env, level):
    flags = dict(env, **study.bench.BULK)
    evidence = {"interrupt": [old.interrupt(stock, work, env),
                              old.interrupt(exe, work, dict(flags, NOVATEX_V3=level))], "errors": []}
    for fault in (*old.prior.old.arena.old.ERRORS, br"\def\m#1aba{#1}\def\f{\m longaa}\f\par"):
        source = b"\\documentclass{article}\n\\begin{document}\n"+fault+b"\n\\end{document}\n"
        previous = None
        for mode in (None, "0", level, "invalid"):
            with tempfile.TemporaryDirectory(dir=work) as temp:
                cwd = Path(temp)
                r = v.common.invoke(exe if mode else stock, cwd, flags if mode else env, source,
                                    mode, key="NOVATEX_V3")
                need(r.returncode == 1 and not (cwd/"main.pdf").exists() and
                     (b"NovaTeX v3 fallback" in r.stderr) == (mode == "invalid"), "Lost scanner failure")
                log = (cwd/"main.log").read_text()
                start = log.index("./main.tex:3:")
                actual = log[start:log.index("\n", log.index("l.3 ", start))]
                previous = previous or actual
                need(previous == actual, "Changed error context")
        evidence["errors"].append(previous)
    return evidence


def run(args):
    twins, root = args.twins.resolve(), args.checkpoint.resolve()
    info = build.kernel.verify(twins, root, build)
    out = build.kernel.native.destination(args.output)
    tests = dict(life=LIFE, cross=old.CROSS, edge=old.prior.EDGE, direct=old.prior.old.DIRECT,
                 align=old.ALIGN, trace=old.prior.old.arena.old.TRACE, shape=old.verify_lookup.SHAPE.encode())
    tests.update({k: (v.FIXTURES/f"cases/{k}.tex").read_bytes() for k in ("math", "cjk", "drawing", "refs")})
    level = args.level
    if level != "store":
        tests["reuse"] = REUSE
    report = dict(binary=info["binary"], reference=info["erased"], level=level,
                  audit=info["audit"], tests={}, complete=False)
    with v.lab.lab(args, out) as (work, setup, trees):
        live, exe = work/"current", root/"checkpoint"
        report.update(format=setup["format"], trees=trees.indexes)
        for key, src in [*tests.items(), ("again", LIFE)]:
            files = {"main.tex": src}
            if key == "shape":
                warm, _ = v.measure(setup, trees, live, "main.tex", files)
                v.lab.reset(live)
            ref, baseline = v.measure(setup, trees, live, "main.tex", files)
            marks = old.witness(live)
            if key == "shape":
                v.g.check_warmup(warm, ref)
            v.lab.reset(live)
            observations = []

            def execute(command, folder, env, stem, inputs):
                flags = dict(study.bench.BULK, NOVATEX_V3=level)
                sample, raw, end = v.study.execute(command, folder, env | flags, stem)
                need(b"NovaTeX " not in raw and (b"NVSTORE " in raw) == info["audit"], "Unexpected owner")
                if info["audit"]:
                    observations.append(counts(raw, level))
                return sample, raw, end

            _, row = v.measure(dict(setup, stock=exe, executor=execute), trees, live, "main.tex", files, ref=ref)
            need(row["bytes"] == "identical" and row["evidence"] == baseline["evidence"] and
                 row["passes"] == baseline["passes"] and old.witness(live) == marks, "Different result "+key)
            if key == "life":
                need(len(marks[0]) == 4 and all(c["grows"] and c["recycled"] for c in observations),
                     "Unexercised growth or numbered token API")
            if key == "reuse":
                need(all(min(c["plan"][k] for k in ("invalidated", "negative", "rejected", "hits",
                                                      "zero", "simple", "general")) for c in observations),
                     "Unexercised definition lifetime")
            if key == "align" and level == "run":
                need(all(c["run"]["align"] for c in observations), "Missing alignment exit")
            record = dict(pdf=row["pdf_sha256"], proof=row["evidence"], marks=marks,
                          revision=row["revision"], passes=row["passes"], pages=row["pages"])
            if key == "life":
                first = record.copy()
            if key == "again":
                need(record == first, "Different cross-project replay")
            record["rss_kib"] = [[s["rss"] for s in item["samples"]] for item in (baseline, row)]
            record["counts"] = observations
            report["tests"][key] = record
            study.f.study.save(out/"checks.json", report)
            v.lab.reset(live)
            print(key, row["passes"], flush=True)
        report.update(faults(work, setup["stock"], exe, trees.arms["B"], level))
    need(build.kernel.verify(twins, root, build) == info, "Build drift")
    report["complete"] = True
    study.f.study.save(out/"checks.json", report)


if __name__ == "__main__":
    p = v.lab.arguments()
    p.add_argument("--checkpoint", required=True, type=Path)
    p.add_argument("--level", choices=build.LEVELS, required=True)
    run(p.parse_args())
