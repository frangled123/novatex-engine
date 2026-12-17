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
FILES = ("tools/build_continuation.py", "engine/continuation.inc", "engine/continuation_tokens.rs",
         "engine/continuation_tokens.h", "engine/continuation_tokens.inc")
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


def backend():
    """Keep the reference checkpoint build reproducible. Adapt just the
    initial descriptor set and an optional parent above the normal stack."""
    code = (ROOT/"engine/checkpoint.inc").read_text()
    replace = prior.replace
    code = replace(code, "static int cp_control =",
                   "static int project_initial, project_saved;\nstatic int cp_control =")
    code = replace(code, "    return (int)fd;", """    const char *boot = getenv("NOVATEX_CONVERGE");
    project_initial = boot && !strcmp(boot, "1");
    return (int)fd;""")
    code = replace(code, "return !e && ok && (seen & 7)",
                   "if (project_initial) return !e && ok && seen == 3;\n    return !e && ok && (seen & 7)")
    code = replace(code, '"SAVE %d %ld %d %ld %d"',
                   'project_initial ? "SEED %d %ld %d %ld %d" : "SAVE %d %ld %d %ld %d"')
    code = replace(code, "    cp_depth++;", """    if (project_initial) project_saved = 1;
    cp_depth++;""")
    code = replace(code, "                cp_reopen(", """                project_initial = 0;
                cp_reopen(""")
    code = replace(code, "cp_depth >= CP_MAX", "cp_depth >= CP_MAX + project_saved")
    return replace(code, "if (cp_depth && (total_pages", "if (cp_depth > project_saved && (total_pages")


def rust_source():
    return (ROOT/"engine/checkpoint_tokens.rs").read_bytes()+b"\n"+(ROOT/FILES[2]).read_bytes()


def rust_object(work, audit):
    target = work/"runs.o"
    flags = ["--cfg", "span_audit"] if audit else []
    subprocess.run(["rustc", "--edition=2021", "--crate-type=lib", "--emit=obj",
                    "-C", "panic=abort", "-C", "opt-level=2", *flags, "-", "-o", target],
                   input=rust_source(), check=True)
    symbols = subprocess.check_output(["nm", "-u", target], text=True)
    need(all(line.split()[-1] in {"calloc", "free", "memcpy", "memset", "memmove"}
             for line in symbols.splitlines()), "Unexpected Rust symbol: "+symbols)
    return target


def runs(unit, code):
    replace = prior.replace
    code = replace(code, '#include "checkpoint_tokens.h"', '''#define cp_span_write cp_run_write
#include "checkpoint_tokens.h"
#undef cp_span_write
#include "continuation_tokens.h"''')
    if unit == "tex/mainbody.c":
        old = (ROOT/"engine/checkpoint_tokens.inc").read_text()
        start = old.index("static void cp_spans_close")
        end = old.index("    cp_span_free(cp_reverse);", start)
        old = old[:start] + """#include "continuation_tokens.inc"
static void cp_spans_close(void)
{
#ifdef NVCP_AUDIT
    cp_run_report();
#endif
""" + old[end:]
        code = replace(code, '#include "checkpoint_tokens.inc"', old)
    if unit == "tex/expand.c":
        code = replace(code, """    if (cp_reverse && !lua_active && iloc)
        cp_span_begin(cp_reverse, fixmem, (size_t)fix_mem_end + 1, ref_count, iloc);""",
                       "    if (cp_reverse) cp_enter(ref_count, iloc);")
    if unit == "tex/textoken.c":
        code = replace(code, "cp_span_fetch(cp_reverse, istart, iloc, &word)",
                       "cp_next(istart, iloc, &word)")
    return code


def hooks(unit, code, audit):
    code = prior.hooks(unit, code, audit)
    if unit != "tex/texfileio.c":
        code = runs(unit, code)
    if unit == "tex/textoken.c":
        code = prior.replace(code, "        if (!get_next_file())", """        extern int project_first;
        extern void project_bootstrap(void);
        if (project_first && iindex == 1 && in_open == 1) project_bootstrap();
        if (!get_next_file())""")
    if unit == "tex/texfileio.c":
        code = prior.replace(code, '#include "checkpoint.inc"',
                             backend() + '\n#include "continuation.inc"')
        line = "    if (n == 0 && bypass_eoln) cp_refill(f, callback_id);"
        code = prior.replace(code, line, """    if (n == 0) {
        if (cp_control == -2) cp_control = cp_enable();
        project_line(f, callback_id, !bypass_eoln);
        if (bypass_eoln && !project_opaque && !project_initial && !project_skip_body)
            cp_refill(f, callback_id);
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
        objects = [rust_object(work, audit)]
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
