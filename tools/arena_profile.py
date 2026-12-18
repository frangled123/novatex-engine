#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Independent diagnostics, never part of paired timings."""
from collections import Counter
import json
from pathlib import Path
import subprocess

if __package__:
    from . import build_frames as old, frame_corpus, lua_trace, verify_frames
else:
    import build_frames as old
    import frame_corpus
    import lua_trace
    import verify_frames

v, need = verify_frames.v, old.need
CLOCKS = ("load_fmt_file", "kpse_find_file", "read_font_info", "ship_out")
HOT = ("get_next", "get_token", "get_x_token", "macro_call", "expand", "main_control",
       "begin_token_list", "end_token_list", "get_avail", "flush_list", "scan_toks")
LAYOUT = (*HOT, "do_zundump", "cp_span_write")


def symbols(binary):
    output = subprocess.check_output(["nm", "-S", binary], text=True)
    return {name: [int(addr, 16), int(size, 16)] for addr, size, kind, name in
            (line.split() for line in output.splitlines() if len(line.split()) == 4)
            if name in LAYOUT and kind in ("t", "T")}


def diagnostic(twins, out):
    inputs = old.recipe.inputs(twins)
    parent = twins/"reference"
    cwd = parent/"texk/web2c"
    log = (parent/"build.log").read_text().splitlines()
    binary, obj = out/"observed", out/"clock.o"
    old.recipe.link(cwd, log, binary)
    need(old.native.sha(binary) == inputs["reference"], "Re-link mismatch")
    args = old.recipe.flags(log, "luatexdir/tex/libluatex_a-dumpdata.o")
    subprocess.run([*args, "-c", old.ROOT/"engine/arena-clock.c", "-o", obj], cwd=cwd, check=True)
    old.recipe.link(cwd, log, binary, diagnostic=obj, wraps=CLOCKS)
    return binary


def decode(binary, raw):
    clock, = [line for line in raw.splitlines() if line.startswith(b"NV22 clock ")]
    fmt, lookup, finds, fonts, reads, page = map(int, clock.split()[2:])
    line, = [line for line in raw.splitlines() if line.startswith(b"NV17 pc ")]
    cpu, count, *pcs = line.split()[2:]
    need(0 <= page <= int(count) == len(pcs) and min(fmt, lookup, finds) > 0, "Lost observations")
    trace = subprocess.check_output(["addr2line", "-f", "-e", binary],
                                    input=b"\n".join(pcs)+b"\n").decode().splitlines()[::2]
    need(len(trace) == len(pcs), "Lost samples")
    return dict(cpu_ns=int(cpu), samples=len(trace), format_ns=fmt, kpse_ns=lookup,
                lookups=finds, fonts_ns=fonts, loads=reads, first_page=page,
                pre=Counter(trace[:page]), total=Counter(trace))


def profile(args):
    out = old.native.destination(args.output)
    binary = diagnostic(args.twins.resolve(), out)
    report = {}
    with v.lab.lab(args, out) as (work, setup, trees):
        for name, _, entry, history, _ in frame_corpus.versions(args):
            if name not in ("lamport", "bulletin", "long", "field", "logbook", "technical"):
                continue
            live, files = work/"current", history[0][1]
            warm, first = v.measure(setup, trees, live, entry, files)
            v.lab.reset(live)
            ref, stock = v.measure(setup, trees, live, entry, files)
            v.g.check_warmup(warm, ref)
            v.lab.reset(live)
            info = report[name] = dict(reference=[s["ns"] for s in stock["samples"]])
            info["warmup"] = [[s["order"] for s in row["samples"]] for row in (first, stock)]
            for tag, exe, parse in (("pc", binary, lambda raw, _: decode(binary, raw)),
                                    ("lua", args.probe.resolve()/"diagnostic", lua_trace.account)):
                row = dict(mode="B", write_order=[])
                v.study.trial(dict(setup, decode=parse), trees, live, dict(entry=entry), files,
                              row, ref, (exe, {}))
                if row["bytes"] != "identical" or v.common.check.evidence(row) != stock["evidence"]:
                    print(name, tag, row["bytes"], flush=True)
                    (out/"difference.json").write_text(json.dumps([stock["evidence"], v.common.check.evidence(row)]))
                need(row["bytes"] == "identical" and v.common.check.evidence(row) == stock["evidence"],
                     "Changed diagnostic result")
                info[tag] = [[s["ns"], s["trace"]] for s in row["samples"]]
                v.lab.reset(live)
            print(name, len(info["reference"]), flush=True)
            (out/"profile.json").write_text(json.dumps(report))


if __name__ == "__main__":
    parser = v.lab.arguments()
    for item in ("ams", "manuals"):
        parser.add_argument("--"+item, type=Path, required=True)
    profile(parser.parse_args())
