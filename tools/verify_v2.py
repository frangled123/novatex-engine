#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Local Linux V2 controls. Retain the same actual resources and per-pass delivery checks."""

import json
import os
from pathlib import Path
import subprocess
import tempfile

if __package__:
    from . import build_v2, check_tokens, review_fmt_restore as common, review_lpeg_span as lab, v2_state
else:
    import build_v2
    import check_tokens
    import review_fmt_restore as common
    import review_lpeg_span as lab
    import v2_state

g, study, need = lab.g, lab.study, lab.need
ROOT = build_v2.ROOT
FIXTURES = ROOT/"benchmarks"


def settings(modules):
    need(set(modules) <= set("ABCD"), "Unknown V2 module")
    return {"NOVATEX_V2_"+m: "1" for m in modules}


def decode(raw, inputs):
    result = {}
    need(b"NovaTeX V2 fallback" not in raw, "Unplanned module fallback")
    for line in raw.splitlines():
        if line.startswith(b"NV2 "):
            _, kind, *values = line.split()
            key = kind.decode()
            need(key not in result, "Duplicate V2 report")
            result[key] = list(map(int, values))
    return result


def check_trace(result, modules):
    if "B" in modules:
        hit, calls, length, data = result["B"]
        need(hit in (0, 1) and calls > 0 and 0 < data < length <= 64 << 20, "No format data")
    else:
        need("B" not in result, "Unexpected format use")
    if "A" in modules:
        used, *sizes = result["A"]
        need(len(sizes) == 8 and min(sizes[:7]) > 0 and (sizes[7] > 0) == ("C" in modules)
             and used == sum(sizes) <= 512 << 20
             and result["reset"] == [0], "Incomplete V2 execution state")
    else:
        need("A" not in result and "reset" not in result, "Unexpected allocator")
    if "C" in modules:
        c = result["C"]
        need(len(c) == 16 and min(c) >= 0 and min(c[0:4]+c[7:10]) > 0 and
             c[3] == c[10]+sum(c[12:13]+c[14:16]) and c[4] >= c[5] and c[4] >= c[6],
             f"Missing or unbalanced scanner evidence {c}")
    else:
        need("C" not in result, "Unexpected macro module")
    if "D" in modules:
        generation, size, order, seen, empty, definition, data, saved, hit, skip, *events = result["D"]
        need(len(events) == 9 and 0 < size <= 8 << 20 and order and generation > 0 and
             seen == empty+definition+data+hit and seen+skip == events[0] and
             0 <= hit <= saved <= seen and not (hit and generation == 1),
             "Missing or unbalanced dependency trace")
        if "C" in modules:
            need(c[2]+c[3]+hit == events[0], "Lost macro call")
    else:
        need("D" not in result, "Unexpected history")


def measure(setup, trees, live, entry, files, *, exe=None, modules="", ref=None, extra=None):
    row = dict(mode="B", write_order=[], revision=g.corpus.revision(files))
    diag = (exe, settings(modules) | (extra or {})) if exe else None
    proof = study.trial(dict(setup, decode=decode), trees, live, {"entry": entry}, files, row, ref, diag)
    if diag:
        for sample in row["samples"]:
            check_trace(sample["trace"], modules)
    row["evidence"] = common.check.evidence(row)
    return proof, row


def summary(row):
    return dict(revision=row["revision"], pages=row["pages"], passes=row["passes"],
                bytes=row.get("bytes"), evidence=row["evidence"], ns=row["ns"],
                rss=max(s["rss"] for s in row["samples"]),
                trace=[s.get("trace") for s in row["samples"]])


def faults(work, setup, env, engine, modules):
    source = (check_tokens.FIXTURE/"error.tex").read_bytes()
    expected = None
    for mode in (None, "", modules, "unknown"):
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            cwd = Path(tmp)
            cfg = env.copy()
            if mode == "unknown":
                cfg["NOVATEX_V2_A"] = "invalid"
            elif mode:
                cfg.update(settings(mode))
            proc = common.invoke(setup["stock"] if mode is None else engine, cwd, cfg, source)
            need(proc.returncode == 1 and not (cwd/"main.pdf").exists(), "Error produced a PDF")
            trace = check_tokens.context((cwd/"main.log").read_text(), source)
            expected = expected or trace
            need(trace == expected, "Macro error changed")
            if mode == "unknown":
                need(b"fallback NOVATEX_V2_A unknown-setting" in proc.stderr, "Silent fallback")
            elif mode:
                check_trace(decode(proc.stderr, None), mode)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        cwd = Path(tmp)
        (cwd/"main.tex").write_bytes(br"\documentclass{article}\begin{document}"
                                    br"\immediate\write16{NV-CANCEL}\loop\iftrue\repeat")
        with subprocess.Popen(common.command(engine), cwd=cwd, env=env | settings(modules),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT) as child:
            try:
                child.communicate(timeout=4)
                raise ValueError("Cancellation witness terminated early")
            except subprocess.TimeoutExpired:
                child.kill()
                raw, _ = child.communicate(timeout=5)
                need(child.returncode < 0 and b"NV-CANCEL" in raw, "Did not reach running job")
    print("Nested error at line 9, disabled/unknown and running cancellation verified", flush=True)
    return study.digest(expected)


def context(work, setup, trees, engine):
    live = work/"current"
    records = {}
    for case in ("core", "drawing"):
        files = {"main.tex": (FIXTURES/"cases"/(case+".tex")).read_bytes()}
        ref, row = measure(setup, trees, live, "main.tex", files)
        lab.reset(live)
        records[case] = files, ref, row["evidence"]
    samples = []
    for index, case in enumerate(("core", "drawing", "core", "drawing", "core")):
        if index == 3:
            error = faults(work, setup, trees.arms["B"], engine, "A")
        files, ref, evidence = records[case]
        _, row = measure(setup, trees, live, "main.tex", files, exe=engine, modules="A", ref=ref)
        need(row["evidence"] == evidence, "Cross-job read/write or output changes")
        lab.reset(live)
        print(case, row["bytes"], row["passes"], row["samples"][0]["trace"], flush=True)
        samples.append(summary(row))
    return dict(error=error, samples=samples)


def invalid_images(work, env, engine, channel):
    """Try changes independently, including the same bytes under a higher-priority name."""
    fd = channel.base
    size = channel.resident_bytes()
    rejected = {}
    for case, reason in (("truncated", "integrity"), ("flipped", "integrity"),
                         ("version", "build-or-abi"), ("search", "selection"),
                         ("shadow", "selection"), ("damaged-format", "format-content")):
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            cwd = Path(tmp)
            (cwd/"main.tex").write_bytes((FIXTURES/"cases/core.tex").read_bytes())
            cfg = env | settings("B")
            if case == "search":
                cfg["TEXFORMATS"] = str(cwd)+":"+env["TEXFORMATS"]
            if case in ("shadow", "damaged-format"):
                # Ask Kpathsea to open another file. Never mutate the installed format.
                data = (Path(env["TEXFORMATS"])/"lualatex.fmt").read_bytes()
                if case == "damaged-format":
                    data = data[:-1]+bytes([data[-1]^1])
                (cwd/"lualatex.fmt").write_bytes(data)
                cfg["TEXFORMATS"] = str(cwd)
            test = os.memfd_create("nv2-negative", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
            try:
                n = size-int(case == "truncated")
                need(os.sendfile(test, fd, 0, n) == n, "Short witness")
                if case in ("flipped", "version"):
                    pos = 2 if case == "version" else n-15
                    os.pwrite(test, bytes([os.pread(fd, 1, pos)[0]^1]), pos)
                v2_state.seal(test)
                cfg["NOVATEX_V2_BASE"] = str(test)
                p = subprocess.run(common.command(engine), cwd=cwd, env=cfg, pass_fds=(test,),
                                   capture_output=True, timeout=25, stdin=subprocess.DEVNULL)
                need(p.returncode == 1 and ("rejected B "+reason).encode() in p.stderr and
                     not (cwd/"main.pdf").exists(), f"Failed rejection {case} {p.stderr[-160:]}")
                rejected[case] = reason
            finally:
                os.close(test)
    return rejected


def foundation(work, setup, trees, engine):
    live = work/"current"
    samples = []
    for modes in ("AB", "B"):
        with v2_state.Session(modes) as session:
            for i, case in enumerate(("core", "drawing", "core") if modes == "AB" else ("core",)):
                files = {"main.tex": (FIXTURES/"cases"/(case+".tex")).read_bytes()}
                ref, original = measure(setup, trees, live, "main.tex", files)
                lab.reset(live)
                _, row = measure(dict(setup, session=session), trees, live, "main.tex", files,
                                 exe=engine, modules=modes, ref=ref)
                need(row["evidence"] == original["evidence"], "Restored execution differs")
                seq = [s["trace"]["B"] for s in row["samples"]]
                need([s[0] for s in seq] == [int(i != 0), 1] and
                     all(s[2] == session.resident_bytes() for s in seq), "Missed reuse")
                print(case, modes, row["bytes"], seq, flush=True)
                samples.append(summary(row))
                lab.reset(live)
            if "A" in modes:
                rejected = invalid_images(work, trees.arms["B"], engine, session)
                print("Rejected", rejected, flush=True)
    return dict(samples=samples, rejected=rejected)


NESTED = br"""\documentclass{article}
\begin{document}
\def\pick#1/#2;#3{(#2:#1:#3)}
\def\stream{\pick{a/{b}}/{c};{d}\pick/e;f\pick{x}{y}/{{z}};{}}
\stream\par
\def\simple#1{[#1]}\def\outertest{\simple{today}\simple\bank}
\def\bank{north}
\begingroup\def\bank{west}\outertest
  \begingroup\gdef\bank{east}\endgroup\outertest\endgroup\par
\catcode33=13 \def!{First}\def\useit{\simple{!}}\useit
\directlua{token.set_macro("bank","south","global")}
\def!{Last}\useit\outertest\par\stream
\end{document}
"""


def macros(work, setup, trees, engine):
    live = work/"current"
    samples = []
    for name in ("order", "dispatch", "nested", "core"):
        src = (NESTED if name == "nested" else
               ((FIXTURES/"cases" if name == "core" else check_tokens.FIXTURE)/(name+".tex")).read_bytes())
        files = {"main.tex": src}
        ref, original = measure(setup, trees, live, "main.tex", files)
        if name == "order":
            baseline = check_tokens.expansion((live/"main.log").read_text())
        lab.reset(live)
        for compare, modules in ((True, "C"), (False, "ABC")):
            with v2_state.Session(modules) as session:
                _, row = measure(dict(setup, session=session), trees, live, "main.tex", files,
                                 exe=engine, modules=modules, ref=ref, extra={"NV2_COMPARE": str(int(compare))})
                need(row["evidence"] == original["evidence"], "Macro resource or output changes")
                if name == "order":
                    need(check_tokens.expansion((live/"main.log").read_text()) == baseline, "Expansion order")
                if name == "dispatch":
                    need((live/"main.log").read_text().count("DISPATCH-LUA=GULL") == 1, "Lua token read")
                for s in row["samples"]:
                    c = s["trace"]["C"]
                    if compare:
                        need(c[10] > 0 and c[13] >= c[10] and not c[4], "Missing scanner oracle")
                    else:
                        need(c[4] and not c[10] and not c[13], "No parameter batches")
                        if name == "nested":
                            need(c[5] >= 12 and c[6] >= 8, "Expected groups and delimiter matches")
                print(name, modules, row["bytes"], row["samples"][0]["trace"]["C"], flush=True)
                samples.append(dict(name=name, modules=modules, **summary(row)))
                lab.reset(live)
    return dict(samples=samples, error=faults(work, setup, trees.arms["B"], engine, "AC"))


CHECKS = {"A": context, "B": foundation, "C": macros}


def run(args):
    if args.stage == "D":
        if __package__:
            from . import v2_dependencies
        else:
            import v2_dependencies
        CHECKS["D"] = v2_dependencies.controls(args.tenkana)
    variant = args.variant.resolve()
    record = build_v2.verify(args.twins.resolve(), variant)
    need(record["audit"], "Use the audit build for qualification")
    output = build_v2.native.destination(args.output)
    with lab.lab(args, output) as (work, setup, trees):
        need(record["inputs"]["reference"] == g.sha(setup["stock"]), "Changed stock")
        data = CHECKS[args.stage](work, setup, trees, variant/"novatex-v2")
        need(record == build_v2.verify(args.twins.resolve(), variant), "Changed build")
    (output/"result.json").write_text(json.dumps(dict(build=record, **data)))


if __name__ == "__main__":
    parser = lab.arguments()
    parser.add_argument("--variant", type=Path, required=True)
    parser.add_argument("--stage", choices=[*CHECKS, "D"], required=True)
    parser.add_argument("--tenkana", type=Path)
    run(parser.parse_args())
