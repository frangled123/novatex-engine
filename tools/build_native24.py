#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Relink the pinned Linux twin with opt-in, immutable native format data."""
import json
from pathlib import Path
import struct
import subprocess
import tempfile
from time import monotonic_ns as clock
import zlib

if __package__:
    from . import build_boot as boot
else:
    import build_boot as boot

ROOT, need, replace, native = boot.ROOT, boot.need, boot.replace, boot.native
recipe = boot.prior.arena.recipe
FILES = ("tools/build_native24.py", "engine/layout_trace.c", "engine/layout.h")
PIN = {
    "utils/managed-sa.c": "682c6040ca7a4589244e177970a426e9cd312a6692e27712d083d2535f803b8f",
    "tex/dumpdata.c": "f61af30358482d6750a698ed93015a2f56ef03d542456ed168e07cd2fe530720",
}
FORMAT = "0d1844a12fce624215be08201ddf1d5984113282999a8aeda39cd07a4208c520"
RUNS = "9970697473432267359e231fbecc6da635bde8b2c02efa405a2a4a6c4f0e3624"


def identity(twins):
    info = boot.identity(twins)
    info["files"].update({name: native.sha(ROOT/name) for name in FILES})
    need(native.sha(twins/"formats/lualatex.fmt") == FORMAT, "Different format, derive a new reviewed layout")
    info.update(layout_format=FORMAT, layout_trace=RUNS, layout_inputs=PIN)
    return info


def verify(twins, out):
    item = json.loads((out/"build.json").read_text())
    need(item["inputs"] == identity(twins) and type(item["audit"]) is bool and
         item["binary"] == native.sha(out/"checkpoint") != item["inputs"]["reference"] and
         item["erased"] == native.sha(out/"erased") == item["inputs"]["reference"] and
         item["ledger"] == native.sha(out/"ledger.so") and item["generated"]["tables"] == boot.TABLES,
         "Changed native build")
    return item


def transcode(raw, trace):
    n, tail = divmod(len(trace), 8)
    need(n and not tail, "Incomplete shape")
    result = bytearray(len(raw))
    at = 0
    for key, repeat in zip(struct.unpack_from(f"<{n}I", trace), struct.unpack_from(f"<{n}I", trace, 4*n)):
        width, count = divmod(key, 1 << 24)
        end = at + width * count * repeat
        need(width in (1, 4, 8, 12) and count and repeat and end <= len(raw), "Invalid extent")
        block = raw[at:end]
        for j in range(width):
            result[at+j:end:width] = block[width-1-j::width]
        at = end
    need(at == len(raw), "Incomplete coverage")
    return result


def layout(twins, work, env):
    start = clock()
    log = (twins/"candidate/build.log").read_text().splitlines()
    subprocess.run(["gcc", "-O2", "-c", ROOT/"engine/layout_trace.c", "-o", work/"trace.o"], check=True)
    recipe.link(twins/"candidate/texk/web2c", log, work/"trace", diagnostic=work/"trace.o",
                wraps=["load_fmt_file", "do_zundump"])
    with tempfile.TemporaryDirectory(dir=work) as name:
        live = Path(name)
        (live/"main.tex").write_bytes(br"\documentclass{article}\begin{document}Test.\end{document}")
        subprocess.run(boot.v.common.command(work/"trace"), cwd=live, check=True, timeout=90,
                       env=dict(env, NOVATEX_DERIVE_LAYOUT="1"), stdout=subprocess.DEVNULL)
        runs = (live/"layout.runs").read_bytes()
    split = clock()
    packed = (twins/"formats/lualatex.fmt").read_bytes()
    need(boot.digest(packed) == FORMAT and boot.digest(runs) == RUNS and len(runs) == 98327*8,
         "Different stock format or read sequence")
    decoder = zlib.decompressobj(31)
    raw = decoder.decompress(packed, 15385855)
    need(decoder.eof and not decoder.unused_data and len(raw) == 15385854, "Incomplete or concatenated gzip")
    image = transcode(raw, runs)
    data = dict(packed=packed, runs=runs, native=image)
    return data, dict(trace_ns=split-start, transcode_ns=clock()-split, image=boot.digest(image),
                      size=sum(map(len, data.values())))


def hooks(unit, code, audit):
    code = boot.hooks(unit, code, audit)
    if unit == "tex/texfileio.c":
        code = replace(code, "void do_zundump(", '#define NV_LAYOUT_OWNER\n#include "layout.h"\nvoid do_zundump(')
        code = replace(code, "if (gz_fmtfile) nv_open_format(",
                       "if (gz_fmtfile && !nv_layout_open(fileno(*f), callbackid)) nv_open_format(")
        code = replace(code, "    if (nv_fmt.data) {", """    if (nv_layout_active) {
        const unsigned char *span = nv_layout_take(item_size, nitems, 1);
        memcpy(p, span, (size_t)item_size * nitems);
        return;
    }
    if (nv_fmt.data) {""")
        code = replace(code, "    nv_close_format();", "    nv_layout_close();\n    nv_close_format();")
    return code


def arrays(unit, code):
    code = replace(code, '#include "ptexlib.h"', '#include "ptexlib.h"\n#include "layout.h"')
    if unit == "utils/managed-sa.c":
        point = "                    a->tree[h][m] = Mxmalloc_array(sa_tree_item, LOWPART);"
        start = code.index("sa_tree undump_sa_tree(")
        return code[:start] + replace(code[start:], point, point+"""
                    if (nv_layout_active) {
                        unsigned words = LOWPART * (n == 2 ? 2 : 1);
                        const unsigned char *p = nv_layout_take(4, 1, words);
                        if (n == 2) memcpy(a->tree[h][m], p, words * 4);
                        else for (l = 0; l < LOWPART; l++)
                            memcpy(&a->tree[h][m][l].uint_value, p + l*4, 4);
                        continue;
                    }""")
    need(unit == "tex/dumpdata.c", "Unknown native unit")
    return replace(code, """    memset(voidcast(fixmem), 0, (fix_mem_max + 1) * sizeof(smemory_word));
    undump_int(fix_mem_end);""", """    if (!nv_layout_active) memset(fixmem, 0, (fix_mem_max + 1) * sizeof(*fixmem));
    undump_int(fix_mem_end);
    if (nv_layout_active) {
        if (fix_mem_min < 0 || fix_mem_end < fix_mem_min || fix_mem_end > fix_mem_max) goto BAD_FMT;
        memset(fixmem, 0, fix_mem_min * sizeof(*fixmem));
        memset(fixmem + fix_mem_end + 1, 0, (fix_mem_max - fix_mem_end) * sizeof(*fixmem));
    }""")


def objects(twins, work, startup, data, audit):
    log = (twins/"candidate/build.log").read_text().splitlines()
    objects = [startup, work/"image.o"]
    asm = '.section .rodata\n'
    for tag, payload in data.items():
        (work/tag).write_bytes(payload)
        symbol = "nv_"+tag+"24"
        asm += f'.balign 16\n.globl {symbol}\n.hidden {symbol}\n{symbol}:\n.incbin "{tag}"\n'
    asm += '.section .note.GNU-stack,"",@progbits\n'
    subprocess.run(["gcc", "-c", "-x", "assembler", "-", "-o", "image.o"], input=asm.encode(),
                   cwd=work, check=True)
    for unit, digest in PIN.items():
        path = twins/"source"/boot.prior.arena.prior.DIRECTORY/unit
        need(native.sha(path) == digest, "Unexpected "+unit)
        obj = "libluatex_a-"+path.stem+".o"
        cc = recipe.flags(log, "luatexdir/"+str(Path(unit).parent/obj))
        if audit:
            cc.append("-DNVCP_AUDIT")
        text = f'#line 1 "../../../source/texk/web2c/luatexdir/{unit}"\n'+arrays(unit, path.read_text())
        subprocess.run([*cc, "-D_GNU_SOURCE", "-I", ROOT/"engine", "-I", path.parent,
                        "-x", "c", "-c", "-", "-o", work/obj], input=text.encode(),
                       cwd=twins/"candidate/texk/web2c", check=True)
        objects.append(work/obj)
    output = work/"native.o"
    subprocess.run(["gcc", "-r", *objects, "-o", output], check=True)
    return output


def build(args):
    twins, out = args.twins.resolve(), native.destination(args.output)
    inputs = identity(twins)
    with boot.v.lab.lab(args, out) as (work, setup, trees):
        data, layout_times = layout(twins, work, trees.arms["B"])
        blob, rules, rows, timings = boot.generated(twins, work, trees)

    def transform(unit, code, audit):
        if unit == "tex/texfileio.c":
            code = (f'#define NV_DATA_CRC {zlib.crc32(data["native"])}u\n'
                    f'#define NV_RUN_CRC {zlib.crc32(data["runs"])}u\n'+code)
        return hooks(unit, code, audit)

    def extra(work, effects):
        module = boot.frozen(twins, work, effects, blob, rules, rows, args.audit)
        return objects(twins, work, module, data, args.audit)

    start = clock()
    report = boot.prior.link(twins, out, args.audit, inputs, transform, extra)
    report.update(generated=timings, layout=layout_times, link_ns=clock()-start)
    (out/"build.json").write_text(json.dumps(report))
    verify(twins, out)
    print("Native", report["binary"], report["layout"])


if __name__ == "__main__":
    parser = boot.v.lab.arguments()
    parser.add_argument("--audit", action="store_true")
    build(parser.parse_args())
