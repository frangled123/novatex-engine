#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Opt-in Linux experiment. Keep the reference, V2 and normal product immutable."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

if __package__:
    from . import build_v2 as v2
else:
    import build_v2 as v2

native, need, ROOT = v2.native, v2.need, v2.ROOT
FILES = ("engine/checkpoint.inc", "engine/checkpoint.rs", "tools/build_checkpoint.py")
DIRECTORY = Path("texk/web2c/luatexdir")


def identity(twins):
    inputs = v2.recipe.inputs(twins)
    return dict(reference=inputs["reference"], format=inputs["format"],
                files={name: native.sha(ROOT/name) for name in FILES})


def verify(twins, out):
    item = json.loads((out/"build.json").read_text())
    need(item["inputs"] == identity(twins) and
         item["binary"] == native.sha(out/"checkpoint") != item["inputs"]["reference"] and
         item["ledger"] == native.sha(out/"ledger.so"), "Changed checkpoint build")
    return item


def replace(code, before, after):
    need(code.count(before) == 1, "Ambiguous engine hook")
    return code.replace(before, after)


def hooks(unit, code, audit):
    if unit == "tex/texfileio.c":
        code = replace(code, '#include "ptexlib.h"', '#include "ptexlib.h"\n#include "checkpoint.inc"')
        start = '        callback_id = read_file_callback_id[n];\n    if (callback_id > 0) {\n        last = first;'
        return replace(code, start, start.replace("    if (callback_id",
                       "    if (n == 0 && bypass_eoln) cp_refill(f, callback_id);\n    if (callback_id"))
    if unit == "tex/expand.c" and audit:
        return replace(code, "void macro_call(void)\n{",
                       "extern long cp_macros;\nvoid macro_call(void)\n{\n    cp_macros++;")
    return code


def build(twins, destination, audit):
    inputs = identity(twins)
    rust = subprocess.check_output(["rustc", "-V"], text=True).strip()
    out = native.destination(destination)
    exe, ledger = out/"checkpoint", out/"ledger.so"
    subprocess.run(["rustc", "--edition=2021", "--crate-type=cdylib", "-C", "panic=abort",
                    "-C", "opt-level=2", "-C", "strip=debuginfo", ROOT/FILES[1], "-o", ledger], check=True)
    for role in ("reference", "candidate"):
        cwd = twins/role/"texk/web2c"
        log = (twins/role/"build.log").read_text(errors="replace").splitlines()
        v2.recipe.link(cwd, log, exe)
        need(native.sha(exe) == inputs["reference"], "Pristine re-link mismatch")
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        archive = work/"libluatex.a"
        shutil.copyfile(cwd/archive.name, archive)
        members = subprocess.check_output(["ar", "t", archive], text=True).splitlines()
        objects = []
        for unit in ("tex/texfileio.c", "tex/expand.c"):
            src = twins/"source"/DIRECTORY/unit
            need(native.sha(src) == v2.SOURCES[unit], "Unexpected source "+unit)
            obj = "libluatex_a-"+src.stem+".o"
            need(members.count(obj) == 1, "Unexpected object layout")
            cc = v2.recipe.flags(log, "luatexdir/"+str(Path(unit).parent/obj))
            if audit:
                cc.append("-DNVCP_AUDIT")
            code = f'#line 1 "../../../source/{DIRECTORY}/{unit}"\n' + hooks(unit, src.read_text(), audit)
            subprocess.run([*cc, "-D_GNU_SOURCE", "-I", ROOT/"engine", "-I", src.parent,
                            "-x", "c", "-c", "-", "-o", work/obj], cwd=cwd, input=code.encode(), check=True)
            objects.append(work/obj)
        subprocess.run(["ar", "rcs", archive, *objects], check=True)
        v2.recipe.link(cwd, log, exe, archive)
    report = dict(inputs=inputs, rust=rust, audit=audit, binary=native.sha(exe), ledger=native.sha(ledger))
    (out/"build.json").write_text(json.dumps(report))
    verify(twins, out)
    print("Checkpoint", "audit" if audit else "ordinary", report["binary"], rust)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audit", action="store_true")
    args = parser.parse_args()
    build(args.twins.resolve(), args.output, args.audit)
