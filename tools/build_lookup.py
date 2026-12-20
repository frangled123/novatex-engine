#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Use the matching Lua interpreter and its native table model and write barriers."""
import shlex
import subprocess
import sys

if __package__:
    from . import build_kernel as kernel, build_lua_trace as lua
else:
    import build_kernel as kernel
    import build_lua_trace as lua

FILES = ("tools/build_lookup.py", "engine/lookup.h")
SOURCES = {
    "lvm.c": lua.DIGESTS["lvm"],
    "ltable.c": "e927bd16a56bd2fef893cdbea4d06232c807c942dd4c09505578923b6090aada",
    "ltable.h": "fc2d833300726ed3f196a986d8e21a02344df27e6061147078a129cb92905620",
    "lvm.h": "adc7d6a0514d85c871323ecc393528d6724a8517664d8c4a0d627477f887076c",
    "lstring.h": "19ed50c84d033c5a2ced831c1a0bb1ec50e7605db912455100488645c6746f1c",
    "lobject.h": "dcf71ef0b0b262db8620eab9bb5c299e4c74d9039c0647fa85ff2771df7b8eba",
}


def patch(unit, code):
    if unit == "tex/mainbody.c":
        return kernel.replace(code, "    nv_start24();", """    nv_start24();
    extern void nv_lookup_start28(void);
    nv_lookup_start28();""")
    return code


def vm_source(twins):
    folder, _, obj, name = lua.unit("lvm")
    cwd = twins/"candidate"/folder
    src = cwd/name
    for unit, pin in SOURCES.items():
        kernel.need(kernel.native.sha(src.with_name(unit)) == pin, "Changed VM source "+unit)
    log = (twins/"candidate/build.log").read_text().splitlines()
    marker = " -MT "+obj+" "
    row, = [s.split(marker)[0].removeprefix("libtool: compile:").strip()
            for s in log if marker in s and s.startswith(("gcc ", "libtool: compile:"))]
    cc = shlex.split(row)
    kernel.need(cc[0] == "gcc" and "-O2" in cc and
                all(s == "-O2" or s.startswith(("-D", "-I", "-W")) for s in cc[1:]), "Different Lua recipe")
    code = kernel.replace(src.read_text(), "#define gettableProtected",
                          '#include "lookup.h"\n#define gettableProtected')
    code = kernel.replace(code, "luaV_fastget(L,t,k,slot,luaH_get)", "luaV_fastget(L,t,k,slot,nv_read28)")
    code = kernel.replace(code, "luaV_fastset(L,t,k,slot,luaH_get,v)", "luaV_fastset(L,t,k,slot,nv_write28,v)")
    return cwd, [*cc, "-I", src.parent, "-I", kernel.ROOT/"engine"], f'#line 1 "{name}"\n'+code


def startup(twins, work, effects, rules, rows, audit):
    prior = kernel.layout.startup(twins, work, effects, rules, rows, audit)
    cwd, flags, code = vm_source(twins)
    if audit:
        flags.append("-DNVCP_AUDIT")
    obj, merged = work/"lvm.o", work/"lookup.o"
    subprocess.run([*flags, "-x", "c", "-c", "-", "-o", obj], input=code.encode(), cwd=cwd, check=True)
    subprocess.run(["gcc", "-r", prior, obj, "-o", merged], check=True)
    return merged


if __name__ == "__main__":
    parser = kernel.boot.v.lab.arguments()
    parser.add_argument("--audit", action="store_true")
    kernel.build(parser.parse_args(), sys.modules[__name__])
