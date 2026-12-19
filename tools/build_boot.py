#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Derive immutable startup inputs from a pinned, document-free LaTeX bootstrap."""
import hashlib
import json
from pathlib import Path
import shlex
import struct
import subprocess
import tempfile
from time import monotonic_ns as clock

if __package__:
    from . import build_witness as prior, verify_witness, build_lua_trace
else:
    import build_witness as prior
    import verify_witness
    import build_lua_trace

v = verify_witness.v
ROOT, native, need, replace = prior.ROOT, prior.native, prior.need, prior.replace
FILES = ("tools/build_boot.py", "tools/build_lua_trace.py", "engine/boot.h", "engine/boot_compile.c",
         "engine/boot_derive.h", "engine/boot_module.h", "engine/boot_pattern.h")
SOURCES = {
    "lpeg": "48af83511bd0d3dbf38909433afe4295e2b1bbbe30440d294fcd7ad57adaaf21",
    "lauxlib": "032f0b05e878eac032b080c921480c99f05bb76bd1bd115b0cb53f7b36e50a90",
}
# All module candidates are frozen before the first compilation. No local
# modules, search results, .luc files or scripts supplied by a user are used.
MODULES = {
    "fontloader-reference.lua": "94a68a99c042ba900619d0951e35d61195d91d60a5b1be0db1bbdbe64f7d253e",
    "fontloader-2023-12-28.lua": "02226780693404d7c80cd363c971082b3f56e27a255d47b17afeb8d97c140ab4",
    "lualibs-basic-merged.lua": "a7970784ab066597d5003ac0e35cecae64784a0e3056aed034ed22397e580c59",
    "lualibs-extended-merged.lua": "ada22ed59f683cfc3a645830201f77c2a3d4d06aaca2924297cef7192b0a9e13",
    "luaotfload-database.lua": "9fb4c512243d7886c873785d1126498e7cfcfc395969593660b211d63707561a",
    "luaotfload-unicode.lua": "53f2e6f79279364a8749fc64b2d542f6d831ae3eae1ad800899bcf9b87f3d4a5",
    "luaotfload-notdef.lua": "357b38767fd2a00bf7105b04ae1019c12662643eaa4cef1098556c7bd98df462",
    "lua-uni-normalize.lua": "d00169176c60d90fe3efa0700ce5bf680b77c8c863124e2222427f5f704660bb",
}
UCD = "ff58e5823bd095166564a006e47d111130813dcf8bf234ef79fa51a870edb48f"
TABLES = "f6272b5376c091d31e4b53211f808ada7c4bcc66e366c465ff219b0b981734cc"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def identity(twins):
    info = prior.identity(twins)
    info["files"].update({f: native.sha(ROOT/f) for f in FILES})
    info.update(modules=MODULES, subject=UCD, tables=TABLES, sources=SOURCES)
    return info


def verify(twins, out):
    item = json.loads((out/"build.json").read_text())
    need(item["inputs"] == identity(twins) and type(item["audit"]) is bool and
         item["binary"] == native.sha(out/"checkpoint") != item["inputs"]["reference"] and
         item["erased"] == native.sha(out/"erased") == item["inputs"]["reference"] and
         item["ledger"] == native.sha(out/"ledger.so") and item["generated"]["tables"] == TABLES,
         "Changed startup build")
    return item


def object_file(twins, work, name, audit, derive=False):
    folder, _, obj, src = build_lua_trace.unit(name)
    cwd = twins/"candidate"/folder
    path = cwd/src
    need(native.sha(path) == SOURCES[name], "Different source "+name)
    code = path.read_text()
    log = (twins/"candidate/build.log").read_text().splitlines()
    marker = " -MT "+obj+" "
    head, = [s.split(marker)[0].removeprefix("libtool: compile:").strip()
             for s in log if marker in s and s.startswith(("gcc ", "libtool: compile:"))]
    cc = shlex.split(head)
    need(cc[0] == "gcc" and "-O2" in cc and all(x.startswith(("-D", "-I", "-W")) or x == "-O2"
                                                for x in cc[1:]), "Unexpected build flags")
    if derive:
        code = replace(code, '#include "lpeg.h"', '#include "lpeg.h"\n#include "boot_derive.h"')
        code = replace(code, "  r = match(L,", "  nv_train(p,i,l);\n  r = match(L,")
        grow = "stack = doublestack(L, &stacklimit, ptop);"
        need(code.count(grow) == 2, "Changed stack growth")
        code = code.replace(grow, "{ nv_training = NULL; "+grow+" }")
        code = replace(code, "        capture[captop].s = NULL;",
                       "        capture[captop].s = NULL;\n        nv_record(o,s,e,op,capture,captop,capsize);")
    elif name == "lpeg":
        code = replace(code, "static int lp_match (", '#include "boot_pattern.h"\nstatic int lp_match (')
        code = replace(code, "  r = match(L,", """  if (nv_replay(L,p,s,l,i,capture,ptop))
    return getcaptures(L,s,s+l,ptop);
  r = match(L,""")
    else:
        cc.append("-D_GNU_SOURCE")
        code = replace(code, "LUALIB_API int luaL_loadfilex (",
                       '#include "boot_module.h"\nLUALIB_API int luaL_loadfilex (')
        code = replace(code, "status = lua_load(L, getF, &lf,", "status = nv_load(L, &lf,")
    if audit:
        cc.append("-DNVCP_AUDIT")
    target = work/(name+".o")
    subprocess.run([*cc, "-I", path.parent, "-I", ROOT/"engine", "-I", work, "-x", "c", "-c", "-",
                    "-o", target], input=(f'#line 1 "{src}"\n'+code).encode(), cwd=cwd, check=True)
    return target


def derive(twins, work, env):
    cwd = twins/"candidate/texk/web2c"
    log = (twins/"candidate/build.log").read_text().splitlines()
    recorder = work/"derive"
    prior.arena.recipe.link(cwd, log, recorder, diagnostic=object_file(twins, work, "lpeg", False, True))
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        live = Path(tmp)
        (live/"main.tex").write_bytes(br"\documentclass{article}\begin{document}Empty.\end{document}")
        subprocess.run(v.common.command(recorder), cwd=live, env=env, check=True, timeout=90,
                       stdout=subprocess.DEVNULL)
        packet = (live/"tables.bin").read_bytes()
    need(digest(packet) == TABLES, "Unrecognized LPeg trace")
    return packet


def tables(packet, blob):
    need(digest(packet) == TABLES and not blob, "Wrong capture origin")
    rules = []
    while packet:
        size, words, count, capacity = struct.unpack_from("<4I", packet)
        subject = packet[16:16+size]
        need(digest(subject) == UCD and (not blob or subject == blob[:size]), "Subject mismatch")
        if not blob:
            blob.extend(subject)
        start, pos = 16+size, 16+size+4*words
        end = pos+count*8
        need(0 < words <= 4096 and 0 < count < capacity <= 1 << 21 and
             not capacity & (capacity-1) and end <= len(packet), "Impossible matching state")
        markers = 0
        for offset, _, kind, length in struct.iter_unpack("<IHBB", packet[pos:end]):
            need(offset+max(0, length-1) <= size and kind in (*range(13), 14), "Out-of-range capture")
            markers += (length == 0)-(kind == 0)
            need(markers >= 0, "Mismatched close")
        need(markers == 0, "Open capture")
        rules.append([words, len(blob), len(blob)+4*words, count, capacity])
        blob.extend(packet[start:end])
        packet = packet[end:]
    need(len(rules) == 4, "Missing bootstrap consumers")
    return rules


def compiler(twins, work):
    src = twins/"source/libs/lua53/lua53-src/src"
    target = work/"compiler"
    subprocess.run(["gcc", "-O2", "-I", src, ROOT/"engine/boot_compile.c", prior.library(twins),
                    "-lm", "-ldl", "-o", target], check=True)
    return target


def prototype(tool, source):
    chunk = subprocess.check_output([tool], input=source)
    need(chunk[:6] == b"\x1bLua\x53\0" and chunk[12:17] == bytes((4, 8, 4, 8, 8)) and
         chunk[34:38] == b"\x04@NV" and len(chunk) > 38, "Different Lua dump format")
    return chunk


def modules(twins, work, blob, roots):
    tool = compiler(twins, work)
    rows, hashes = [], {}
    for name, stamp in MODULES.items():
        path, = [p for root in roots for p in root.rglob(name) if p.is_file()]
        source = path.read_bytes()
        need(digest(source) == stamp and source[:1] not in (b"#", b"\x1b"), "Unverified script "+name)
        chunk = prototype(tool, source)
        rows.append([len(blob), len(source), len(blob)+len(source), len(chunk)])
        hashes[name] = digest(chunk)
        blob.extend(source)
        blob.extend(chunk)
    return rows, hashes


def header(path, name, fields, rows, prefix=""):
    data = ",\n".join("    {"+",".join(map(str, row))+"}" for row in rows)
    path.write_text(prefix+f"struct nv_{name} {{ int {fields}; }};\n"
                    f"static const struct nv_{name} nv_{name}s[] = {{\n"+data+"\n};\n")


def hooks(unit, code, audit):
    code = prior.hooks(unit, code, audit)
    if unit == "tex/textoken.c":
        code = replace(code, '#include "witness.h"', '#include "witness.h"\n#include "boot.h"')
        code = replace(code, "        extern int project_first;", """        extern int project_first;
        static int nv_open = 1;
        if (nv_open && iindex == 1 && in_open == 1) {
            nv_open = 0;
            nv_boot_finish();
        }""")
    return code


def generated(twins, work, trees):
    start = clock()
    packet = derive(twins, work, trees.arms["B"])
    blob = bytearray()
    rules = tables(packet, blob)
    part = clock()
    rows, hashes = modules(twins, work, blob, trees.mirrors)
    return blob, rules, rows, dict(tables=digest(packet), rules=rules, modules=hashes,
                                  data=digest(blob), size=len(blob), derive_ns=part-start, module_ns=clock()-part)


def frozen(twins, work, effects, blob, rules, rows, audit):
    header(work/"boot_tables.h", "rule", "words,program,positions,count,capacity", rules,
           f"#define NV_SUBJECT_SIZE {rules[0][1]}\n")
    header(work/"boot_modules.h", "module", "source,size,chunk,length", rows)
    (work/"data.bin").write_bytes(blob)
    asm = b""".section .rodata
.globl nv_blob
.hidden nv_blob
nv_blob:
.incbin "data.bin"
.section .note.GNU-stack,"",@progbits
"""
    subprocess.run(["gcc", "-c", "-x", "assembler", "-", "-o", "blob.o"], input=asm, cwd=work, check=True)
    objects = [object_file(twins, work, name, audit) for name in SOURCES]
    output = work/"startup.o"
    subprocess.run(["gcc", "-r", effects, *objects, work/"blob.o", "-o", output], check=True)
    return output


def build(args):
    twins, out = args.twins.resolve(), native.destination(args.output)
    inputs = identity(twins)
    with v.lab.lab(args, out) as (work, setup, trees):
        blob, rules, rows, timings = generated(twins, work, trees)
    report = prior.link(twins, out, args.audit, inputs, hooks,
                        lambda tmp, so: frozen(twins, tmp, so, blob, rules, rows, args.audit))
    report["generated"] = timings
    (out/"build.json").write_text(json.dumps(report))
    verify(twins, out)
    print("Startup", report["binary"], timings["size"])


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.add_argument("--audit", action="store_true")
    build(parser.parse_args())
