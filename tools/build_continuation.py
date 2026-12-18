#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build the opt-in project-aware engine from the same pristine O2 archives."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

if __package__:
    from . import build_checkpoint as prior
else:
    import build_checkpoint as prior

need, ROOT, native = prior.need, prior.ROOT, prior.native
recipe = prior.v2.recipe
FILES = ("tools/build_continuation.py", "engine/continuation.inc")
PIN = {"tex/texfileio.c": "49ae7b8112bf42f648b34cfb139b1f8d61afd3321071acad4cb9c8691fbec072"}


def identity(twins):
    record = prior.identity(twins)
    record["files"].update({name: native.sha(ROOT/name) for name in FILES})
    return record


def verify(twins, out):
    item = json.loads((out/"build.json").read_text())
    need(item["inputs"] == identity(twins) and
         item["binary"] == native.sha(out/"checkpoint") != item["inputs"]["reference"] and
         item["ledger"] == native.sha(out/"ledger.so"), "Changed project build")
    return item


def hooks(unit, code, audit):
    code = prior.hooks(unit, code, audit)
    if unit == "tex/texfileio.c":
        code = prior.replace(code, '#include "checkpoint.inc"',
                             '#include "checkpoint.inc"\n#include "continuation.inc"')
        line = "    if (n == 0 && bypass_eoln) cp_refill(f, callback_id);"
        code = prior.replace(code, line, """    if (n == 0) {
        if (cp_control == -2) cp_control = cp_enable();
        project_line(f, callback_id, !bypass_eoln);
        if (bypass_eoln && !project_opaque) cp_refill(f, callback_id);
    }""")
        marker = "    fn = pack_file_name(cur_name, cur_area, cur_ext);\n    while (1) {"
        code = prior.replace(code, marker, marker.replace("    while", "    project_enter();\n    while"))
    return code


def build(twins, destination, audit):
    inputs = identity(twins)
    out = native.destination(destination)
    exe, ledger = out/"checkpoint", out/"ledger.so"
    subprocess.run(["rustc", "--edition=2021", "--crate-type=cdylib", "-C", "panic=abort",
                    "-C", "opt-level=2", "-C", "strip=debuginfo", ROOT/prior.FILES[1], "-o", ledger], check=True)
    for role in ("reference", "candidate"):
        cwd = twins/role/"texk/web2c"
        log = (twins/role/"build.log").read_text(errors="replace").splitlines()
        recipe.link(cwd, log, exe)
        need(native.sha(exe) == inputs["reference"], "Pristine re-link mismatch")
    sources = twins/"source"/prior.DIRECTORY
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        archive = work/"libluatex.a"
        shutil.copyfile(cwd/archive.name, archive)
        members = subprocess.check_output(["ar", "t", archive], text=True).splitlines()
        objects = [prior.rust_object(work, audit)]
        for unit in dict.fromkeys([*PIN, *prior.token_sources(sources)]):
            src = sources/unit
            if unit in PIN:
                need(native.sha(src) == PIN[unit], "Unexpected source "+unit)
            obj = "libluatex_a-"+src.stem+".o"
            need(members.count(obj) == 1, "Unexpected object layout "+unit)
            cc = recipe.flags(log, "luatexdir/"+str(Path(unit).parent/obj))
            if audit:
                cc.append("-DNVCP_AUDIT")
            code = f'#line 1 "../../../source/{prior.DIRECTORY}/{unit}"\n' + hooks(unit, src.read_text(), audit)
            subprocess.run([*cc, "-D_GNU_SOURCE", "-I", ROOT/"engine", "-I", src.parent,
                            "-x", "c", "-c", "-", "-o", work/obj], cwd=cwd, input=code.encode(), check=True)
            objects.append(work/obj)
        subprocess.run(["ar", "rcs", archive, *objects], check=True)
        recipe.link(cwd, log, exe, archive)
    report = dict(inputs=inputs, rust=subprocess.check_output(["rustc", "-V"], text=True).strip(),
                  audit=audit, binary=native.sha(exe), ledger=native.sha(ledger))
    (out/"build.json").write_text(json.dumps(report))
    verify(twins, out)
    print("Continuation", "audit" if audit else "ordinary", report["binary"])


if __name__ == "__main__":
    parser = prior.argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audit", action="store_true")
    args = parser.parse_args()
    build(args.twins.resolve(), args.output, args.audit)
