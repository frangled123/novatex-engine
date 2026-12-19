#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Optional semantic revocation in a relinked, separately identified O2 candidate."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

if __package__:
    from . import build_arena as arena
else:
    import build_arena as arena

ROOT, native, need, replace = arena.ROOT, arena.native, arena.need, arena.replace
FILES = ("tools/build_witness.py", "engine/witness.h", "engine/witness.inc", "engine/witness_io.c")
PIN = {
    **arena.PIN,
    "tex/scanning.c": "e2f717308e740195d94f4f738122fcaac40ab3f0434f284b5033412386f40bd0",
    "tex/extensions.c": "42f0663892f8562ccb5b5d6a5b8803d3ea471e416811c2d46c5a782195faa2ff",
    "lua/lcallbacklib.c": "0474338f507c7aa20ad58b3ae6931d4fbe244762e7abe550e3d6074789faeab0",
}


def hooks(unit, code, audit):
    if unit in (*arena.UNITS, *arena.PIN):
        code = arena.hooks(unit, code, audit)
    code = replace(code, '#include "ptexlib.h"', '#include "ptexlib.h"\n#include "witness.h"')

    def after(marker, text):
        return replace(code, marker, marker+"\n    "+text)
    if unit == "tex/texfileio.c":
        project = (ROOT/"engine/continuation.inc").read_text()
        # Every-job initialization belongs to the pinned format. The
        # physical transition, not the first open(), starts user execution.
        project = replace(project, "if (project_initial)\n            project_first = 1;",
                          "project_first = 1;")
        project = replace(project, "project_first = 0;",
                          "project_first = 0;\n    nv_watching = cp_control >= 0;\n    if (!project_initial) return;")
        project = replace(project, "    cp_send(msg);", """    cp_send(msg);
    /* The host can bind the open descriptor even for nested project files.
       A replacement at the same input level must acquire a fresh label. */
    switch (cp_read()) {
    case 'Y': nv_local[in_open] = 1; break;
    case 'N': nv_local[in_open] = 0; break;
    default: _exit(74);
    }""")
        project = project.replace("        project_opaque = 1;",
                                  '        nv_deny("opaque-reader");\n        project_opaque = 1;')
        code = replace(code, '#include "continuation.inc"', project+'\n#include "witness.inc"')
        code = after("static void cp_hold(FILE *input, off_t pos)\n{", "NV_EVENT(captures);")
        code = after("if (cp_control == -2) cp_control = cp_enable();", "    NV_EVENT(lines);")
        code = after("boolean lua_a_open_out(alpha_file * f, char *fn, int n)\n{", "nv_opening(fn);")
        code = after("int open_outfile(FILE ** f, const char *name, const char *mode)\n{", "nv_opening(name);")
        if audit:
            code = after("static void cp_finish(void)\n{", "nv_report();")
            loader = (ROOT/"engine/arena_inflate.h").read_text()
            loader = replace(loader, "#include <dlfcn.h>", "#include <dlfcn.h>\n#include <malloc.h>")
            loader = replace(loader, "    src = malloc(length);", """    struct rusage before, peak;
    if (getrusage(RUSAGE_SELF, &before)) nv_bad_format("memory-start");
    src = malloc(length);""")
            loader = replace(loader, "    release(decoder);", r"""    if (getrusage(RUSAGE_SELF, &peak))
        nv_bad_format("memory-peak");
    fprintf(stderr, "\nNVBUFFERS %zu %zu %ld %ld\n", malloc_usable_size(src),
            malloc_usable_size(dst), before.ru_maxrss, peak.ru_maxrss);
    release(decoder);""")
            code = replace(code, '#include "arena_inflate.h"', loader)
    if unit == "tex/textoken.c":
        code = after("if (!get_next_file())\n            goto RESTART;",
                     "    if (nv_watching) nv_input_token();")
        marker = "cur_cs = active_to_cs(cur_chr, false);"
        need(code.count(marker) == 4, "Changed active readers")
        code = code.replace(marker, "NV_EVENT(active_tokens); "+marker)
        code = replace(code, "            luatokencall(s, sn);",
                       "            NV_EVENT(lua_chunks);\n            luatokencall(s, sn);")
    if unit == "tex/expand.c":
        code = after("void expand(void)\n{", """NV_EVENT(expansions);
    if (nv_watching && nv_random(cur_cmd, cur_chr)) nv_deny("random-expansion");""")
    if unit == "tex/scanning.c":
        code = after("static boolean short_scan_something_internal(int cmd, int chr, int level, boolean negative)\n{",
                     'NV_EVENT(internals);\n    if (nv_watching && nv_clock(cmd, chr)) nv_deny("clock-scan");')
    if unit == "tex/extensions.c":
        code = after("void do_extension(int immediate, int deferred)\n{", "NV_EVENT(extensions);")
        code = after("void write_out(halfword p)\n{", "NV_EVENT(writes);")
    if unit == "lua/lcallbacklib.c":
        code = after("static int callback_register(lua_State * L)\n{",
                     'NV_EVENT(registrations);\n    if (nv_watching) nv_deny("callback-change");')
        code = after("int i;\n        lua_active++;", "    NV_EVENT(callbacks);")
        code = replace(code, "        ret = do_run_callback(0, values, args);", """
        if (nv_watching && (i == process_input_buffer_callback || i == process_output_buffer_callback ||
                           i == open_read_file_callback || i == find_write_file_callback))
            nv_deny("callback-io");
        ret = do_run_callback(0, values, args);""")
    return code


def lua_effects(work, library):
    # Keep the original ABI and the original static code. Only rewrite
    # undefined calls in the intended three objects, checking every import.
    names = ("liolib.o", "lmathlib.o", "loslib.o")
    subprocess.run(["ar", "x", library, *names], cwd=work, check=True)
    effects = ("fopen64 popen tmpfile64 random srandom time clock getenv system setlocale "
               "mkstemp64 remove rename").split()
    symbols = subprocess.check_output(["nm", "-u", *names], cwd=work, text=True)
    need(all(" U "+s+"\n" in symbols for s in effects), "Changed Lua library ABI")
    args = ["--redefine-sym="+s+"=nv_"+s for s in effects]
    for obj in names:
        subprocess.run(["objcopy", *args, obj], cwd=work, check=True)
    subprocess.run(["gcc", "-D_GNU_SOURCE", "-O2", "-c", ROOT/"engine/witness_io.c", "-o", "io.o"],
                   cwd=work, check=True)
    target = work/"effects.o"
    subprocess.run(["gcc", "-r", "io.o", *names, "-o", target], cwd=work, check=True)
    return target


def library(twins):
    return twins/"candidate/libs/lua53/.libs/libtexlua53.a"


def identity(twins):
    inputs = arena.identity(twins)
    inputs["lua53"] = native.sha(library(twins))
    inputs["files"].update({p: native.sha(ROOT/p) for p in FILES})
    return inputs


def verify(twins, out):
    item = json.loads((out/"build.json").read_text())
    need(item["inputs"] == identity(twins) and type(item["audit"]) is bool and
         item["binary"] == native.sha(out/"checkpoint") != item["inputs"]["reference"] and
         item["erased"] == native.sha(out/"erased") == item["inputs"]["reference"] and
         item["ledger"] == native.sha(out/"ledger.so"), "Changed witness build")
    return item


def link(twins, out, audit, inputs, transform=hooks, extra=None):
    exe, ledger = out/"checkpoint", out/"ledger.so"
    subprocess.run(["rustc", "--edition=2021", "--crate-type=cdylib", "-C", "panic=abort",
                    "-C", "opt-level=2", "-C", "strip=debuginfo", ROOT/arena.prior.FILES[1], "-o", ledger],
                   check=True)
    cwd = twins/"candidate/texk/web2c"
    log = (twins/"candidate/build.log").read_text(errors="replace").splitlines()
    arena.recipe.link(cwd, log, out/"erased")
    need(native.sha(out/"erased") == inputs["reference"], "Different pristine control")
    src = twins/"source"/arena.prior.DIRECTORY
    need(set(arena.UNITS) <= set(arena.prior.token_sources(src)), "Changed token units")
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        archive = work/"libluatex.a"
        shutil.copyfile(cwd/archive.name, archive)
        members = subprocess.check_output(["ar", "t", archive], text=True).splitlines()
        objects = [arena.rust_object(work, audit)]
        for unit in (*PIN, *arena.UNITS):
            f = src/unit
            if unit in PIN:
                need(native.sha(f) == PIN[unit], "Unexpected "+unit)
            obj = "libluatex_a-"+f.stem+".o"
            need(members.count(obj) == 1, "Unexpected object layout "+unit)
            cc = arena.recipe.flags(log, "luatexdir/"+str(Path(unit).parent/obj))
            if audit:
                cc.append("-DNVCP_AUDIT")
            code = f'#line 1 "../../../source/{arena.prior.DIRECTORY}/{unit}"\n'+transform(unit, f.read_text(), audit)
            subprocess.run([*cc, "-D_GNU_SOURCE", "-I", ROOT/"engine", "-I", f.parent,
                            "-x", "c", "-c", "-", "-o", work/obj], cwd=cwd, input=code.encode(), check=True)
            objects.append(work/obj)
        subprocess.run(["ar", "rcs", archive, *objects], check=True)
        effects = lua_effects(work, library(twins))
        if extra:
            effects = extra(work, effects)
        arena.recipe.link(cwd, log, exe, archive, effects)
    return dict(inputs=inputs, rust=subprocess.check_output(["rustc", "-V"], text=True).strip(),
                audit=audit, erased=native.sha(out/"erased"), binary=native.sha(exe), ledger=native.sha(ledger))


def build(twins, destination, audit):
    inputs = identity(twins)
    out = native.destination(destination)
    report = link(twins, out, audit, inputs)
    (out/"build.json").write_text(json.dumps(report))
    verify(twins, out)
    print("Witness", "audit" if audit else "ordinary", report["binary"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audit", action="store_true")
    args = parser.parse_args()
    build(args.twins.resolve(), args.output, args.audit)
