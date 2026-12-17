#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build an opt-in V2 engine, reusing only the verified O2 twin object trees."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

if __package__:
    from . import build_fmt_restore as recipe
else:
    import build_fmt_restore as recipe

native, need, ROOT = recipe.native, recipe.need, recipe.ROOT
PATCH = "patches/0012-v2.patch"
FILES = ("engine/v2/arena.rs", "engine/v2/context.h", "engine/v2/context.inc",
         "engine/v2/image.inc", "engine/v2/spans.rs", "engine/v2/macro.inc", "engine/v2/history.inc")
SOURCES = {
    "tex/equivalents.c": "5e89e3d84ff32199d7778490b3a02f1a8f3dadc42d5eecb414c86bfdf54c100c",
    "tex/textcodes.c": "daeb3d915e6fc16c864ddcf8c92d0e25b713b271bfeca8971383c59d391f6a16",
    "tex/scanning.c": "e2f717308e740195d94f4f738122fcaac40ab3f0434f284b5033412386f40bd0",
    "lua/lcallbacklib.c": "0474338f507c7aa20ad58b3ae6931d4fbe244762e7abe550e3d6074789faeab0",
    "tex/primitive.c": "a5f2bd4c817a8cd31dbf55005ff8599411827bbfe15f94e486b6bf8dd244abe4",
    "tex/expand.c": "296e1d202b21e9c1eb8825fff099188c6cfe738f8b7fe479ccd18dad7f83d12e",
    "tex/texfileio.c": recipe.SOURCES["tex/texfileio.c"],
    "tex/mainbody.c": "1d56b3ce6d92b61c996757151b887eaf2442ce10f7f55bfb15a932ce6cc08901",
    "tex/dumpdata.c": recipe.SOURCES["tex/dumpdata.c"],
    "tex/textoken.c": "0bb9bced245c6880073e1eccda96d9d097126f5ba87ebea2729bc6fd052b1dc7",
}


def identity(twins):
    fixed = recipe.inputs(twins)
    items = {p: native.sha(ROOT/p) for p in (PATCH, *FILES, "tools/build_v2.py")}
    return dict(reference=fixed["reference"], format=fixed["format"], files=items)


def verify(twins, directory):
    record = json.loads((directory/"build.json").read_text())
    need(record["inputs"] == identity(twins) and
         record["binary"] == native.sha(directory/"novatex-v2") != record["inputs"]["reference"],
         "Changed V2 build or source")
    return record


def build(twins, destination, audit):
    inputs = identity(twins)
    out = native.destination(destination)
    exe = out/"novatex-v2"
    mode = ["-DNV2_AUDIT"] if audit else []
    rust = subprocess.check_output(["rustc", "-V"], text=True).strip()
    build_id = hashlib.sha256(json.dumps([inputs, rust, mode], sort_keys=True).encode()).hexdigest()
    for role in ("reference", "candidate"):
        cwd = twins/role/"texk/web2c"
        log = (twins/role/"build.log").read_text(errors="replace").splitlines()
        recipe.link(cwd, log, exe)
        need(native.sha(exe) == inputs["reference"], "Pristine re-link mismatch")
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        source = work/"texk/web2c/luatexdir"
        for unit, digest in SOURCES.items():
            src = twins/"source/texk/web2c/luatexdir"/unit
            need(native.sha(src) == digest, "Unexpected source " + unit)
            (source/unit).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, source/unit)
        subprocess.run(["git", "apply", "--whitespace=error-all",
                        "--directory="+work.relative_to(ROOT).as_posix(), PATCH], check=True, cwd=ROOT)
        arena = work/"arena.o"
        subprocess.run(["rustc", "--edition=2021", "-C", "panic=abort", "-C", "opt-level=2",
                        "--crate-type", "lib", "--emit=obj", ROOT/FILES[0], "-o", arena], check=True)
        symbols = subprocess.check_output(["nm", "-u", arena], text=True)
        need(all(line.split()[-1] in {"calloc", "realloc", "free", "memset", "memcpy", "memmove"}
                 for line in symbols.splitlines()), "Unexpected Rust dependencies")
        archive = work/"libluatex.a"
        shutil.copyfile(cwd/archive.name, archive)
        members = subprocess.check_output(["ar", "t", archive], text=True).splitlines()
        objects = [arena]
        for unit in SOURCES:
            obj = "libluatex_a-"+Path(unit).stem+".o"
            need(members.count(obj) == 1, "Unexpected archive layout")
            cc = recipe.flags(log, "luatexdir/"+str(Path(unit).parent/obj))
            src = "texk/web2c/luatexdir/"+unit
            code = f'#line 1 "../../../source/{src}"\n'.encode() + (source/unit).read_bytes()
            subprocess.run([*cc, *mode, "-D_GNU_SOURCE", f'-DNV2_ID="{build_id}"',
                            '-DNV2_FORMAT="'+inputs["format"]+'"', "-I", ROOT/"engine",
                            "-I", (twins/"source"/src).parent, "-x", "c", "-c", "-", "-o", work/obj],
                           cwd=cwd, input=code, check=True)
            objects.append(work/obj)
        subprocess.run(["ar", "rcs", archive, *objects], check=True)
        recipe.link(cwd, log, exe, archive)
    report = dict(inputs=inputs, rust=rust, audit=audit, build=build_id, binary=native.sha(exe))
    (out/"build.json").write_text(json.dumps(report))
    verify(twins, out)
    print("V2", "audit" if audit else "ordinary", report["binary"], rust)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audit", action="store_true")
    args = parser.parse_args()
    build(args.twins.resolve(), args.output, args.audit)
