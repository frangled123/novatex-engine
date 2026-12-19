#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Relink the fixed native image with bounded sparse reads and lazy zero fill."""
import json
from pathlib import Path
import subprocess
from time import monotonic_ns as clock
import zlib

if __package__:
    from . import build_native24 as previous
else:
    import build_native24 as previous

boot, native, ROOT = previous.boot, previous.native, previous.ROOT
replace, need = previous.replace, previous.need
POOL = "tex/stringpool.c"
UNITS = previous.PIN | {POOL: "1cfeda5aa4a340c1537a82673e0fc8d6455c7e3c4ff304ea00e8548cb9231ed5"}


def identity(twins):
    data = previous.identity(twins)
    data["files"].update({k: native.sha(ROOT/k) for k in ("engine/bulk25.h", "tools/build_bulk25.py")})
    data.update(bulk_inputs=UNITS, allocator=native.sha(twins/"source/texk/web2c/cpascal.h"))
    need(data["allocator"] == "e59a033e7595e28b89f0422d35548c3017da2e5443d057d3c198536d9ad5d971",
         "Unreviewed array sizes")
    return data


def verify(twins, folder):
    record = json.loads((folder/"build.json").read_text())
    need(record["inputs"] == identity(twins) and type(record["audit"]) is bool and
         record["binary"] == native.sha(folder/"checkpoint") != record["inputs"]["reference"] and
         record["erased"] == native.sha(folder/"erased") == record["inputs"]["reference"] and
         record["ledger"] == native.sha(folder/"ledger.so") and record["generated"]["tables"] == boot.TABLES and
         record["layout"]["image"] == "f00658295dd8749310ad5a7ae1cc544e15f6c6c2a637da6d6e8dc2a44e6f50b0",
         "Changed bulk build")
    return record


def arrays(unit, text):
    # The distribution's xmallocarray(T,n) allocates n+1 entries. Retain
    # the extra slot, the original allocator family and all free/reallocs.
    if unit == POOL:
        code = replace(text, '#include "ptexlib.h"', '#include "ptexlib.h"\n#include "bulk25.h"')
        return replace(code, """    string_pool = xmallocarray(lstring, s);
    _string_pool = string_pool - STRING_OFFSET;
    memset(string_pool, 0, s * sizeof(lstring));""", """    if (nv_bulk25) {
        string_pool = (lstring *)xcalloc((size_t)s + 1, sizeof(lstring));
    } else {
        string_pool = xmallocarray(lstring, s);
        memset(string_pool, 0, s * sizeof(lstring));
    }
    _string_pool = string_pool - STRING_OFFSET;""")
    code = replace(previous.arrays(unit, text), '#include "layout.h"', '#include "layout.h"\n#include "bulk25.h"')
    if unit == "tex/dumpdata.c":
        original = """    hash = xmallocarray(two_halves, (unsigned) (1 + hash_top));
    memset(hash, 0, sizeof(two_halves) * (unsigned) (hash_top + 1));"""
        code = replace(code, original, """    if (nv_bulk25) {
        hash = (two_halves *)xcalloc((size_t)hash_top + 2, sizeof(*hash));
    } else {
"""+original+"\n    }")
        code = replace(code, "    fixmem = xmallocarray(smemory_word, fix_mem_max + 1);",
                       """    fixmem = nv_bulk25 ? (smemory_word *)xcalloc((size_t)fix_mem_max + 2, sizeof(*fixmem))
                       : xmallocarray(smemory_word, fix_mem_max + 1);""")
        code = replace(code, "        memset(fixmem, 0, fix_mem_min * sizeof(*fixmem));",
                       "        if (!nv_bulk25) memset(fixmem, 0, fix_mem_min * sizeof(*fixmem));")
        return replace(code, "        memset(fixmem + fix_mem_end + 1,",
                       "        if (!nv_bulk25) memset(fixmem + fix_mem_end + 1,")
    start = code.index("sa_tree undump_sa_tree(")
    body = replace(code[start:], "    a->stack_type = n;", """    a->stack_type = n;
    nv_window25 window = {0};
    if (nv_bulk25) window = nv_window_open25();""")
    need(body.count("undump_qqqq(f);") == 2, "Changed flag representation")
    body = body.replace("undump_qqqq(f);",
                        "if (nv_bulk25) memcpy(&f, nv_part25(&window, 1), sizeof(f)); else undump_qqqq(f);")
    body = replace(body, "const unsigned char *p = nv_layout_take(4, 1, words);",
                   """const unsigned char *p = nv_bulk25 ? nv_part25(&window, words)
                                                           : nv_layout_take(4, 1, words);""")
    return code[:start]+replace(body, "\n    return a;\n}", """
    if (nv_bulk25) nv_window_end25(window);
    return a;
}""")


def objects(twins, work, startup, data, audit):
    # Keep the previous recipe immutable so the original controls still
    # verify. Embed the same bytes once, with no second sparse index.
    cwd = twins/"candidate/texk/web2c"
    log = (twins/"candidate/build.log").read_text().splitlines()
    parts = [startup, work/"image.o"]
    asm = ".section .rodata\n"
    for tag, payload in data.items():
        (work/tag).write_bytes(payload)
        symbol = "nv_blob" if tag == "blob" else "nv_"+tag+"24"
        asm += f'.balign 16\n.globl {symbol}\n.hidden {symbol}\n{symbol}:\n.incbin "{tag}"\n'
    asm += '.section .note.GNU-stack,"",@progbits\n'
    subprocess.run(["gcc", "-c", "-x", "assembler", "-", "-o", "image.o"], input=asm.encode(),
                   cwd=work, check=True)
    for unit, digest in UNITS.items():
        path = twins/"source"/boot.prior.arena.prior.DIRECTORY/unit
        need(native.sha(path) == digest, "Unexpected "+unit)
        obj = "libluatex_a-"+path.stem+".o"
        cc = previous.recipe.flags(log, "luatexdir/"+str(Path(unit).parent/obj))
        if audit:
            cc.append("-DNVCP_AUDIT")
        code = f'#line 1 "../../../source/texk/web2c/luatexdir/{unit}"\n'+arrays(unit, path.read_text())
        subprocess.run([*cc, "-D_GNU_SOURCE", "-I", ROOT/"engine", "-I", path.parent, "-x", "c", "-c",
                        "-", "-o", work/obj], input=code.encode(), cwd=cwd, check=True)
        parts.append(work/obj)
    output = work/"bulk.o"
    subprocess.run(["gcc", "-r", *parts, "-o", output], check=True)
    return output


def build(args):
    twins, out = args.twins.resolve(), native.destination(args.output)
    inputs = identity(twins)
    with boot.v.lab.lab(args, out) as (work, setup, trees):
        data, costs = previous.layout(twins, work, trees.arms["B"])
        blob, rules, rows, times = boot.generated(twins, work, trees)

    def transform(unit, text, audit):
        code = previous.hooks(unit, text, audit)
        if unit == "tex/texfileio.c":
            code = replace(code, '#include "layout.h"', '#include "layout.h"\n#include "bulk25.h"')
            code = replace(code, "!nv_layout_open(", "!nv_select25(")
            code = replace(code, "    nv_layout_close();", "    nv_finish25();")
            code = (f'#define NV_DATA_CRC {zlib.crc32(data["native"])}u\n'
                    f'#define NV_RUN_CRC {zlib.crc32(data["runs"])}u\n'+code)
        return code

    def extra(work, effects):
        startup = previous.startup(twins, work, effects, rules, rows, args.audit)
        return objects(twins, work, startup, dict(data, blob=blob), args.audit)

    start = clock()
    report = boot.prior.link(twins, out, args.audit, inputs, transform, extra)
    report.update(layout=costs, generated=times, link_ns=clock()-start)
    (out/"build.json").write_text(json.dumps(report))
    verify(twins, out)
    print("Bulk", report["binary"], costs)


if __name__ == "__main__":
    parser = boot.v.lab.arguments()
    parser.add_argument("--audit", action="store_true")
    build(parser.parse_args())
