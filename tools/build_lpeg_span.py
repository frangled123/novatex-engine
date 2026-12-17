#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Private LPeg diagnostics from the existing verified GCC O2 twins."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

if __package__:
    from . import build_lua_trace as base, build_fmt_restore as recipe
else:
    import build_lua_trace as base
    import build_fmt_restore as recipe

native, need = base.native, base.require
OBSERVER = "engine/lpeg-observe.c"
HEADER = "16759da1c90bd85c9374cc1c985083db0017ac846fa20f6d4dbb9e66f55f3a96"


def counting(body):
    # After these exact lines in the reviewed source, in the census only.
    after = {
        489: "const char *start = s;",
        493: "count_span(p->i.key, s - start, s < e);",
        545: "++failures;",
        1409: "getinstr(compst, compst->ncode-1).i.key = classify(st.cs);",
        1631: "++compiled; has_eligible = 0;",
        1636: "eligible_patterns += has_eligible;",
        1858: "++calls;",
        1873: "++calls;",
        1934: "++dynamic;",
        2161: "++captures;",
        3345: "++matches;",
    }
    lines = body.splitlines(keepends=True)
    for line, text in after.items():
        lines[line-1] += f"{text}\n#line {line+1}\n".encode()
    return b"".join(lines)


def build(twins, destination):
    _, info = base.check_twins.verify_install(twins)
    need(sys.platform == "linux" and info["arch"] == "x86_64" and info["optimization"] == "O2" and
         info["upstream"]["commit"] == "6a300188053b8f2ded89dbd52293732a706b9c0e", "Need pinned Linux O2")
    out = native.destination(destination)
    directory, lib, obj, src = base.unit("lpeg")
    observer = native.ROOT/OBSERVER
    role = twins/"reference"
    cwd = role/directory
    source = cwd/src
    need(native.sha(source) == base.DIGESTS["lpeg"] and native.sha(source.with_suffix(".h")) == HEADER,
         "Changed LPeg source")
    log = (role/"build.log").read_text(errors="replace").splitlines()
    flags = recipe.flags(log, obj)
    member = out/Path(obj).name
    library = out/lib
    shutil.copyfile(cwd/lib, library)
    need(subprocess.check_output(["ar", "t", library], text=True).splitlines().count(member.name) == 1,
         "Archive member")
    base.link(log, cwd, out/"sample", {})
    original = native.sha(twins/"bin/luahbtex")
    need(native.sha(out/"sample") == original, "Different relink")
    # No changes in the sampled LPeg object except debug information.
    debug = out/"debug.o"
    subprocess.run([*flags, "-g", "-c", src, "-o", debug], cwd=cwd, check=True)
    for name, path in (("original", cwd/obj), ("debug", debug)):
        subprocess.run(["objcopy", "-O", "binary", "-j", ".text", path, out/name], check=True)
    need((out/"original").stat().st_size and native.sha(out/"original") == native.sha(out/"debug"),
         "Debug symbols changed machine code")
    subprocess.run(["gcc", "-O2", "-DNV17_SAMPLE", "-c", observer, "-o", out/"timer.o"], check=True)
    subprocess.run(["ld", "-r", debug, out/"timer.o", "-o", member], check=True)
    for name in ("sample", "count"):
        if name == "count":
            body = f'#line 1 "{src}"\n'.encode() + counting(source.read_bytes())
            subprocess.run([*flags, "-I", source.parent, "-include", observer, "-x", "c", "-c",
                            "-", "-o", member], cwd=cwd, check=True, input=body)
        subprocess.run(["ar", "rcs", library, member], check=True)
        base.link(log, cwd, out/name, {lib: library})
    record = dict(reference=original, format=info["format_sha256"], source=native.sha(source),
                  observer=native.sha(observer), text=native.sha(out/"debug"),
                  sample=native.sha(out/"sample"), count=native.sha(out/"count"))
    (out/"build.json").write_text(json.dumps(record))
    print(record)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    build(args.twins.resolve(), args.output)
