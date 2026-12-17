#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build a private, alternate sparse-table reader from verified O2 twin objects."""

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

ROOT = native.ROOT
PATCH = "patches/0010-fmt-restore.patch"
FILES = ("engine/novatex-fmt-leaves.h", "engine/fmt-diagnostic.c")
SOURCES = {
    "tex/dumpdata.c": "f61af30358482d6750a698ed93015a2f56ef03d542456ed168e07cd2fe530720",
    "tex/texfileio.c": "49ae7b8112bf42f648b34cfb139b1f8d61afd3321071acad4cb9c8691fbec072",
    "utils/managed-sa.c": "682c6040ca7a4589244e177970a426e9cd312a6692e27712d083d2535f803b8f",
}
WRAPS = ("load_fmt_file", "undump_sa_tree")
OBSERVE = ("gzread", "do_zundump", "xmalloc", "memcpy")
need = check_twins.require


def flags(log, obj):
    marker = " -MT " + obj + " "
    line, = [s for s in log if s.startswith("gcc ") and marker in s]
    args = shlex.split(line.split(marker)[0])
    need("-O2" in args and all(a.startswith(("-I", "-D", "-W")) or a == "-O2" for a in args[1:]),
         "Unrecognized compiler options")
    return args


def link(cwd, log, binary, library=None, diagnostic=None, wraps=()):
    prefix = "libtool: link: ./CXXLD.sh -Wreturn-type -Wno-write-strings -O2 -o luahbtex "
    line, = [s for s in log if s.startswith(prefix)]
    args = shlex.split(line[len(prefix):])
    for arg in args:
        if arg not in ("-Wl,--export-dynamic", "-lm"):
            need(not arg.startswith(("@", "-")) and arg.endswith((".a", ".o"))
                 and (cwd/arg).resolve().is_relative_to(cwd.parents[1]), "Unexpected link input")
    need(args.count("libluatex.a") == 1, "LuaTeX archive")
    if library:
        args[args.index("libluatex.a")] = library
    if diagnostic:
        args = [diagnostic, *("-Wl,--wrap="+f for f in wraps), *args, "-ldl"]
    subprocess.run(["./CXXLD.sh", "-Wreturn-type", "-Wno-write-strings", "-O2", "-o", binary, *args],
                   cwd=cwd, stdout=subprocess.DEVNULL, check=True)


def inputs(twins):
    _, info = check_twins.verify_install(twins)
    need(sys.platform == "linux" and info["arch"] == "x86_64" and info["optimization"] == "O2"
         and info["upstream"]["commit"] == "6a300188053b8f2ded89dbd52293732a706b9c0e",
         "Expected the pinned Linux x86-64 O2 pair")
    return dict(reference=native.sha(twins/"bin/luahbtex"), format=info["format_sha256"],
                builder=native.sha(Path(__file__)), **{f: native.sha(ROOT/f) for f in (PATCH, *FILES)})


def stamp(twins, out):
    return dict(inputs=inputs(twins), binaries={f: native.sha(out/f)
                for f in ("candidate", "audit-stock", "audit-test", "clock-stock", "clock-test")})


def build(twins, out):
    verified = inputs(twins)
    directory = Path("texk/web2c/luatexdir")
    source = out/"source"
    for unit, digest in SOURCES.items():
        src = twins/"source"/directory/unit
        need(native.sha(src) == digest, "Source mismatch in " + unit)
        dst = source/directory/unit
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    subprocess.run(["git", "apply", "--whitespace=error-all",
                    "--directory="+source.relative_to(ROOT).as_posix(), PATCH], cwd=ROOT, check=True)

    # A clean re-link must reproduce each original before substituting three objects.
    for role, tag, binary in (("reference", "stock", "luahbtex"), ("candidate", "test", "novatex")):
        base = twins/role
        cwd = base/"texk/web2c"
        log = (base/"build.log").read_text(errors="replace").splitlines()
        exe = out/"candidate"
        link(cwd, log, exe)
        need(native.sha(exe) == native.sha(twins/"bin"/binary), "Unmodified link differs")
        library = None
        if role == "candidate":
            library = out/"libluatex.a"
            shutil.copyfile(cwd/library.name, library)
            members = subprocess.check_output(["ar", "t", library], text=True).splitlines()
            for unit in SOURCES:
                obj = "libluatex_a-"+Path(unit).stem+".o"
                need(members.count(obj) == 1, "Unexpected archive layout")
                cc = flags(log, "luatexdir/"+str(Path(unit).parent/obj))
                body = ('#line 1 "../../../source/'+str(directory/unit)+'"\n').encode()
                body += (source/directory/unit).read_bytes()
                subprocess.run([*cc, "-I", ROOT/"engine", "-I", (twins/"source"/directory/unit).parent,
                                "-x", "c", "-c", "-", "-o", out/obj], input=body, cwd=cwd, check=True)
                subprocess.run(["ar", "rcs", library, out/obj], check=True)
            link(cwd, log, exe, library)
            need(native.sha(exe) != verified["reference"], "Missing alternate reader")
        for prefix, defines, wraps in (("audit", [], WRAPS + OBSERVE), ("clock", ["-DNV_FMT_CLOCK"], WRAPS)):
            cc = flags(log, "luatexdir/tex/libluatex_a-dumpdata.o")
            obj = out/(prefix+".o")
            subprocess.run([*cc, *defines, "-c", ROOT/FILES[1], "-o", obj], cwd=cwd, check=True)
            link(cwd, log, out/(prefix+"-"+tag), library, obj, wraps)
    record = stamp(twins, out)
    need(record["inputs"] == verified, "Inputs changed")
    (out/"build.json").write_text(json.dumps(record, indent=2)+"\n")
    print(record)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    build(args.twins.resolve(), native.destination(args.output))
