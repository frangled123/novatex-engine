#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Opt-in Linux experiment. Keep the reference, V2 and normal product immutable."""
import argparse
import json
import hashlib
import re
from pathlib import Path
import shutil
import subprocess
import tempfile

if __package__:
    from . import build_v2 as v2
else:
    import build_v2 as v2

native, need, ROOT = v2.native, v2.need, v2.ROOT
FILES = ("engine/checkpoint.inc", "engine/checkpoint.rs", "tools/build_checkpoint.py",
         "engine/checkpoint_tokens.rs", "engine/checkpoint_tokens.h", "engine/checkpoint_tokens.inc")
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


def token_sources(root):
    access = re.compile(rb"\b(?:(?:set_)?token_(?:ref_count|link|info)|(?:fast_)?(?:get_avail|store_new_token)|"
                        rb"free_avail|add_token_ref|fixmem)\b")
    items = sorted((p.relative_to(root).as_posix(), native.sha(p))
                   for p in root.rglob("*") if p.suffix in (".c", ".h") and access.search(p.read_bytes()))
    digest = hashlib.sha256(json.dumps(items).encode()).hexdigest()
    need(digest == "9fa71d8c9df7a3e9fcdb9aaeb0b9911aa61828da0b7154ca34df8aa059b28aa2", "Changed token writers")
    # printing.c is in a separate engine-specific archive. Its only access
    # is a read for show_token_list, and its bytes are in the digest above.
    return [unit for unit, _ in items if unit.endswith(".c") and unit != "tex/printing.c"]


def token_hooks(unit, code, audit):
    # The only writable aliases after ptexlib.h go through cp_edit(). Leave
    # reads const so that a missed lvalue fails the native build.
    add = '#include "ptexlib.h"\n#include "checkpoint_tokens.h"'
    if unit == "tex/mainbody.c":
        add += '\n#include "checkpoint_tokens.inc"'
        marker = "    buffer = xmallocarray(packed_ASCII_code,"
        code = replace(code, marker, "    cp_spans_open();\n"+marker)
    code = replace(code, '#include "ptexlib.h"', add)
    code = re.sub(r"\btoken_(link|info|ref_count)(\(\w+\))(?=\s*(?:=(?!=)|\+\+))",
                  lambda m: ("cp_link" if m[1] == "link" else "cp_value")+m[2], code)
    if unit == "tex/expand.c":
        marker = "    begin_token_list(ref_count, macro);\n    iname = warning_index;\n    iloc = token_link(r);"
        code = replace(code, marker, marker + """
    if (cp_reverse && !lua_active && iloc)
        cp_span_begin(cp_reverse, fixmem, (size_t)fix_mem_end + 1, ref_count, iloc);""")
    if unit == "tex/textoken.c":
        code = replace(code, "decr(token_ref_count(p))", "decr(cp_value(p))")
        code = replace(code, """    register halfword t = token_info(iloc);
    /*tex Move to next. */
    iloc = token_link(iloc);""", """    halfword t;
    smemory_word word;
    if (cp_reverse && token_type == macro &&
        cp_span_fetch(cp_reverse, istart, iloc, &word)) {
#ifdef NVCP_AUDIT
        extern uint64_t cp_hits;
        if (word.hhlh != token_info(iloc) || word.hhrh != token_link(iloc))
            abort();
        cp_hits++;
#endif
        t = word.hhlh;
        iloc = word.hhrh;
    } else {
        t = token_info(iloc);
        iloc = token_link(iloc);
    }""")
    return code


def rust_object(work, audit):
    target = work/"spans.o"
    flags = ["--cfg", "span_audit"] if audit else []
    subprocess.run(["rustc", "--edition=2021", "--crate-type=lib", "--emit=obj",
                    "-C", "panic=abort", "-C", "opt-level=2", *flags,
                    ROOT/"engine/checkpoint_tokens.rs", "-o", target], check=True)
    symbols = subprocess.check_output(["nm", "-u", target], text=True)
    need(all(line.split()[-1] in {"calloc", "free", "memcpy", "memset", "memmove"}
             for line in symbols.splitlines()), "Unexpected Rust symbol: "+symbols)
    return target


def hooks(unit, code, audit):
    if unit == "tex/texfileio.c":
        code = replace(code, '#include "ptexlib.h"', '#include "ptexlib.h"\n#include "checkpoint.inc"')
        start = '        callback_id = read_file_callback_id[n];\n    if (callback_id > 0) {\n        last = first;'
        return replace(code, start, start.replace("    if (callback_id",
                       "    if (n == 0 && bypass_eoln) cp_refill(f, callback_id);\n    if (callback_id"))
    code = token_hooks(unit, code, audit)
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
        objects = [rust_object(work, audit)]
        for unit in ["tex/texfileio.c", *token_sources(twins/"source"/DIRECTORY)]:
            src = twins/"source"/DIRECTORY/unit
            if unit in v2.SOURCES:
                need(native.sha(src) == v2.SOURCES[unit], "Unexpected source "+unit)
            obj = "libluatex_a-"+src.stem+".o"
            need(members.count(obj) == 1, "Unexpected object layout "+unit)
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
