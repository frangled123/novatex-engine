#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Relink a private Linux O2 diagnostic from a trusted build_twins build tree."""

import argparse
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

if __package__:
    from . import build_twins as native, check_twins
else:
    import build_twins as native
    import check_twins

require = check_twins.require
HEADER = native.ROOT / "engine/lua-startup.h"
# Line numbers below are insertion points *after* lines in these exact files.
DIGESTS = {
    "ldo": "2d0a7727deef66a04a455a4616c92931d2fafc08b140b4a3f3afa805e9921dab",
    "lvm": "70b57c5a2f2ba8f19d48b0dacd1ee23ee28323ba084bef2a2686348cee5d96a4",
    "loadlib": "0517816a39ed07ae05ba51ba236f789cea2f9e50a8a884448d0aefcbb969edb1",
    "lauxlib": "032f0b05e878eac032b080c921480c99f05bb76bd1bd115b0cb53f7b36e50a90",
    "liolib": "6a231878523d95452c352811e3487277841764d685d7b6fea45c8aad36367744",
    "luainit": "93bdde639f88e59fd30ef8d90b8b301a06a823ea6988fa63173dd285260878f3",
    "luastuff": "ad4615078ed20c10979bf79584cf3a0a986f80c5f0996797707c9fe1aac90f63",
    "lkpselib": "d968ee1afd9bc92c53fab0cdee7cc68ceb0ff9bf982ce443f5c8a42a34a16b57",
    "lpeg": "48af83511bd0d3dbf38909433afe4295e2b1bbbe30440d294fcd7ad57adaaf21",
    "pathsearch": "18d475e28cab75c3294b9c45e3c40930cfbe6377dd1929cafe142dcd845403e7",
}

HOOKS = {
    "ldo": {
        378: "if (nv14_active) nv14_return(ci);",
        460: "if (nv14_enabled) nv14_lua(ci, p->source ? getstr(p->source) : NULL, p->linedefined);",
        728: "int nv14_checkpoint = nv14_top;",
        730: "if (nv14_active) nv14_unwind(nv14_checkpoint);",
    },
    "lvm": {1169: "if (nv14_active) nv14_tail(nci, oci);"},
    "loadlib": {
        583: 'NV14_IN("searcher", name);',
        584: 'NV14_OUT("searcher", i);',
        598: 'NV14_IN("require", name);',
        601: 'NV14_OUT("require", lua_toboolean(L, -1));',
        605: 'NV14_IN("resolve", name);',
        606: 'NV14_OUT("resolve", 0);',
        608: 'NV14_IN("run", name);',
        609: 'NV14_OUT("run", 0);',
    },
    "luainit": {
        680: 'NV14_IN("alt", name);',
        681: 'NV14_OUT("alt", filename != NULL);',
        682: 'NV14_IN("literal", name);',
        683: 'NV14_OUT("literal", filename != NULL);',
        714: 'NV14_IN("kpse", name);',
        715: 'NV14_OUT("kpse", filename != NULL);',
    },
    "luastuff": {
        239: 'NV14_IN("loadfile", fname);',
        240: 'NV14_OUT("loadfile", status == LUA_OK);',
        273: 'NV14_IN("dofile", fname);',
        275: 'NV14_OUT("dofile", 1);',
    },
    "lkpselib": {
        196: 'NV14_IN("find", st);',
        249: 'NV14_OUT("find", !lua_isnil(L, -1));',
    },
    "lauxlib": {
        653: 'NV14_IN("read", NULL);',
        654: 'NV14_OUT("read", *size);',
        708: 'NV14_IN("file", filename);',
        726: 'int prefix = lf.n; NV14_IN(c == LUA_SIGNATURE[0] ? "binary" : "compile", filename);',
        727: 'NV14_OUT(c == LUA_SIGNATURE[0] ? "binary" : "compile", prefix);',
        729: 'NV14_OUT("file", status == LUA_OK && !readstatus);',
    },
    "liolib": {
        264: 'NV14_IN("open", filename);',
        265: 'if (nv14_active) nv14_open(p->f); NV14_OUT("open", p->f != NULL);',
        510: 'if (nv14_active) nv14_read(f);',
        513: 'NV14_IN("data_read", NULL);',
        514: 'NV14_OUT("data_read", nr);',
        517: 'if (nv14_active) nv14_data(lua_tolstring(L, -1, NULL), lua_rawlen(L, -1));',
    },
    "lpeg": {
        3348: 'if (nv14_active && l >= 4096) nv14_match(s, l);',
        3358: 'if (nv14_active && l >= 4096) nv14_leave("match", l);',
    },
    "pathsearch": {
        155: "unsigned long seen = 0; if (nv14_active) nv14_dir(this_dir_name);",
        156: "int opened = thisdir != NULL;",
        170: "seen++;",
        191: "if (nv14_active) nv14_scanned(opened, seen);",
        325: "if (nv14_active) nv14_path(4);",  # new directory, before suffix loop
        343: "if (nv14_active && readable_file_p == kpathsea_readable_file) nv14_path(3);",
        694: "if (nv14_active) nv14_path(1);",  # ls-R
        696: "if (nv14_active) nv14_path(0);",
        706: "if (nv14_active) nv14_path(2);",  # exact directory search
        708: "if (nv14_active) nv14_path(0);",
    },
}


def instrument(source, name):
    require(native.sha(source) == DIGESTS[name], f"Source drift in {name}")
    lines = source.read_bytes().splitlines(keepends=True)
    if name == "lpeg":
        # End after evaluating getcaptures exactly once, including its Lua work.
        require(lines[3360].strip() == b"return getcaptures(L, s, r, ptop);", "LPeg exit")
        lines[3360] = (b'int n = getcaptures(L, s, r, ptop);\n'
                       b'if (nv14_active && l >= 4096) nv14_leave("match", l);\nreturn n;\n')
    for index, text in HOOKS[name].items():
        lines[index - 1] += f"{text}\n#line {index + 1}\n".encode()
    return b"".join(lines)


def unit(name):
    if name == "pathsearch":
        return ("texk/kpathsea", ".libs/libkpathsea.a", "libkpathsea_la-pathsearch.lo",
                "../../../source/texk/kpathsea/pathsearch.c")
    if name in ("luainit", "luastuff"):
        return "texk/web2c", "libluahbtexspecific.a", f"libluahbtexspecific_a-{name}-hb.o", f"{name}-hb.c"
    if name in ("lkpselib", "lpeg"):
        lib, folder = ("luatex", "lua") if name == "lkpselib" else ("luamisc", "luapeg")
        sub = "luatexdir/" + folder
        return ("texk/web2c", f"lib{lib}.a", f"{sub}/lib{lib}_a-{name}.o",
                f"../../../source/texk/web2c/{sub}/{name}.c")
    return ("libs/lua53", ".libs/libtexlua53.a", f"lua53-src/src/{name}.lo",
            f"../../../source/libs/lua53/lua53-src/src/{name}.c")


def link(records, cwd, target, copies):
    prefix = "libtool: link: ./CXXLD.sh -Wreturn-type -Wno-write-strings -O2 -o luahbtex "
    line, = [line for line in records if line.startswith(prefix)]
    inputs = shlex.split(line.removeprefix(prefix))
    for i, arg in enumerate(inputs):
        if arg in ("-Wl,--export-dynamic", "-lm"):
            continue
        require(not arg.startswith(("-", "@")) and arg.endswith((".a", ".o"))
                and (cwd / arg).resolve().is_relative_to(cwd.parents[1]), "Link input")
        if Path(arg).name in copies:
            inputs[i] = copies[Path(arg).name]
    require(all(inputs.count(p) == 1 for p in copies.values()), "Archive substitution")
    subprocess.run(["./CXXLD.sh", "-Wreturn-type", "-Wno-write-strings", "-O2", "-o",
                    target, *inputs], check=True, cwd=cwd, stdout=subprocess.DEVNULL)


def build(twins, output):
    _, info = check_twins.verify_install(twins)
    require(sys.platform == "linux" and info["optimization"] == "O2", "Need Linux GCC O2")
    root = native.destination(output)
    ref = twins / "reference"
    records = (ref / "build.log").read_text(errors="replace").splitlines()
    target = root / "diagnostic"
    link(records, ref / "texk/web2c", target, {})
    baseline = info["binaries"]["reference"]["sha256"]
    require(native.sha(target) == baseline, "Unmodified relink differs")
    copies = {}
    for name in HOOKS:
        folder, library, obj, src = unit(name)
        cwd = ref / folder
        source = cwd / src
        # Recover just the original compiler options. Never evaluate shell recipes.
        marker = f" -MT {obj} "
        args, = [line.split(marker)[0].removeprefix("libtool: compile:").strip()
                 for line in records if marker in line and line.startswith(("gcc ", "libtool: compile:"))]
        cc, *flags = shlex.split(args)
        require(cc == "gcc" and "-O2" in flags and all(
            a.startswith(("-I", "-D", "-W")) or a == "-O2" for a in flags), "GCC recipe")
        if name == "ldo":
            flags.append("-DNV14_COLLECTOR")
        body = f'#line 1 "{src}"\n'.encode() + instrument(source, name)
        member = root / Path(obj).with_suffix(".o").name
        subprocess.run(["gcc", *flags, "-I", source.parent, "-include", HEADER,
                        "-x", "c", "-c", "-", "-o", member], cwd=cwd, input=body, check=True)
        archive = root / Path(library).name
        if archive.name not in copies:
            copies[archive.name] = archive
            shutil.copyfile(cwd / library, archive)
        members = subprocess.check_output(["ar", "t", archive], text=True).splitlines()
        require(members.count(member.name) == 1, "Non-unique archive member")
        subprocess.run(["ar", "rcs", archive, member], check=True)
    link(records, ref / "texk/web2c", target, copies)
    check_twins.verify_install(twins)
    stamp = dict(reference=baseline, diagnostic=native.sha(target), header=native.sha(HEADER),
                 builder=native.sha(Path(__file__)), format=info["format_sha256"])
    require(stamp["diagnostic"] != baseline, "No instrumentation")
    (root / "trace.json").write_text(json.dumps(stamp, indent=2) + "\n")
    print(stamp)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    build(args.twins.resolve(), args.output)
