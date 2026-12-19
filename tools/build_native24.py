#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Relink the pinned Linux twin with opt-in, immutable native format data."""
import json
from pathlib import Path
import shlex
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
FILES = ("tools/build_native24.py", "engine/layout_trace.c", "engine/layout.h",
         "engine/unicode24.h", "engine/fused24.h")
LUA = {"lpeg": boot.SOURCES["lpeg"], "ldo": boot.build_lua_trace.DIGESTS["ldo"],
       "lbaselib": "82859824326ca8e74dcabcca73003c18cde1cad3109c143a980fd7dbf4c56d68"}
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
    info.update(layout_format=FORMAT, layout_trace=RUNS, layout_inputs=PIN, vm=LUA)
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
    if unit == "tex/mainbody.c":
        code = replace(code, "    nv_start();", """    nv_start();
    extern void nv_start24(void);
    nv_start24();""")
    if unit == "tex/expand.c":
        code = replace(code, '#include "arena_scan.h"', '#include "arena_scan.h"\n#include "fused24.h"')
        code = replace(code, "    if (nv_live && nv_safe()) {", """    if (nv_fused) {
        if (nv_immediate()) return;
        NV_FUSE(nv_slow24++);
    }
    if (nv_live && nv_safe()) {""")
        start = code.index("void get_x_token(void)\n{")
        end = code.index("void x_token(void)", start)
        code = code[:start]+replace(code[start:end], "    get_next();",
                                    "    if (nv_fused && nv_chain24()) return;\n    get_next();")+code[end:]
    if unit == "tex/textoken.c":
        code = replace(code, "            nv_boot_finish();", """            extern void nv_unicode_end(void);
            nv_unicode_end();
            nv_boot_finish();""")
    if unit == "tex/texfileio.c":
        # This hint can suppress an attempt, never authorize a restore.
        # Report only a physical, still open entry. No guessed byte counts.
        code = replace(code, '#include "witness.inc"', (ROOT/"engine/witness.inc").read_text())
        code = replace(code, '        snprintf(message, sizeof(message), "DENY %s", reason);', """
        const char *hint = getenv("NOVATEX_ADAPTIVE");
        off_t stop = -1;
        if (hint && !strcmp(hint,"1") && in_open >= 1 && input_file_callback_id[1] <= 0 &&
            input_file[1] && cp_regular(fileno(input_file[1]), cp_entry))
            stop = ftello(input_file[1]);
        if (stop > 0 && stop <= CP_BYTES)
            snprintf(message, sizeof(message), "DENY %s@%ld", reason, (long)stop);
        else snprintf(message, sizeof(message), "DENY %s", reason);""")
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


def vm_source(twins, name):
    folder, _, obj, src = boot.build_lua_trace.unit(name)
    cwd = twins/"candidate"/folder
    path = cwd/src
    need(native.sha(path) == LUA[name], "Unexpected "+name)
    marker = " -MT "+obj+" "
    log = (twins/"candidate/build.log").read_text().splitlines()
    head, = [s.split(marker)[0].removeprefix("libtool: compile:").strip()
             for s in log if marker in s and s.startswith(("gcc ", "libtool: compile:"))]
    cc = shlex.split(head)
    need(cc[0] == "gcc" and "-O2" in cc and all(x.startswith(("-D", "-I", "-W")) or x == "-O2"
                                                for x in cc[1:]), "Unexpected Lua flags")
    code = path.read_text()
    if name == "lpeg":
        # Cposition consumes only s; initialize before correctkeys and
        # codecapture. Keep the comparison of every capture key intact.
        code = replace(code, "  newemptycap(L, Cposition);", "  newemptycap(L, Cposition)->key = 0;")
        code = replace(code, "static int lp_match (", '#include "boot_pattern.h"\nstatic int lp_match (')
        code = replace(code, "  r = match(L,", """  if (nv_replay(L,p,s,l,i,capture,ptop))
    return getcaptures(L,s,s+l,ptop);
  r = match(L,""")
    elif name == "lbaselib":
        code = replace(code, "LUAMOD_API int luaopen_base (lua_State *L) {", """lua_CFunction const nv_builtin_number = luaB_tonumber;
LUAMOD_API int luaopen_base (lua_State *L) {
  extern void nv_unicode_start(void);
  nv_unicode_start();""")
    else:
        code = replace(code, "int luaD_precall (", '#include "unicode24.h"\nint luaD_precall (')
        code = replace(code, "      n = (*f)(L);", """      if (nv_unicode && f == nv_builtin_number && nv_fast_number(L, ci)) n = 1;
      else n = (*f)(L);""")
    return cwd, [*cc, "-I", path.parent, "-I", ROOT/"engine"], f'#line 1 "{src}"\n'+code


def startup(twins, work, effects, rules, rows, audit):
    boot.header(work/"boot_tables.h", "rule", "words,program,positions,count,capacity", rules,
                f"#define NV_SUBJECT_SIZE {rules[0][1]}\n")
    boot.header(work/"boot_modules.h", "module", "source,size,chunk,length", rows)
    parts = [effects, boot.object_file(twins, work, "lauxlib", audit)]
    for name in LUA:
        cwd, cc, code = vm_source(twins, name)
        if audit:
            cc.append("-DNVCP_AUDIT")
        parts.append(work/(name+".o"))
        subprocess.run([*cc, "-I", work, "-x", "c", "-c", "-", "-o", parts[-1]],
                       input=code.encode(), cwd=cwd, check=True)
    output = work/"startup.o"
    subprocess.run(["gcc", "-r", *parts, "-o", output], check=True)
    return output


def objects(twins, work, startup, data, audit):
    log = (twins/"candidate/build.log").read_text().splitlines()
    objects = [startup, work/"image.o"]
    asm = '.section .rodata\n'
    for tag, payload in data.items():
        (work/tag).write_bytes(payload)
        symbol = "nv_blob" if tag == "blob" else "nv_"+tag+"24"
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
        module = startup(twins, work, effects, rules, rows, args.audit)
        return objects(twins, work, module, dict(data, blob=blob), args.audit)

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
