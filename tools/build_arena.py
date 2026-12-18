#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Relink the opt-in single-store engine and a pristine compile-out control."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

if __package__:
    from . import build_frames as old
else:
    import build_frames as old

prior, recipe, PIN = old.prior, old.recipe, old.PIN
native, need, ROOT, replace = old.native, old.need, old.ROOT, old.replace
FILES = ("tools/build_arena.py", "engine/arena.rs", "engine/arena.h",
         "engine/arena.inc", "engine/arena_scan.h", "engine/arena_inflate.h")
UNITS = ("tex/mainbody.c", "tex/inputstack.c", "tex/expand.c", "tex/maincontrol.c", "tex/textoken.c")


DECODER = Path("/usr/lib/x86_64-linux-gnu/libdeflate.so.0")


def identity(twins):
    inputs = old.identity(twins)
    inputs["files"].update({name: native.sha(ROOT/name) for name in FILES})
    inputs["decoder"] = native.sha(DECODER) if DECODER.is_file() else None
    return inputs


def verify(twins, out):
    item = json.loads((out/"build.json").read_text())
    need(item["inputs"] == identity(twins) and type(item["audit"]) is bool and
         item["binary"] == native.sha(out/"checkpoint") != item["inputs"]["reference"] and
         item["erased"] == native.sha(out/"erased") == item["inputs"]["reference"] and
         item["ledger"] == native.sha(out/"ledger.so"), "Changed arena build")
    return item


def macro(code):
    """Version at the call boundary. Neither loop checks an enable flag."""
    entry = "void macro_call(void)\n{"
    start = code.index(entry)
    ordinary = code[start:]
    body = replace(ordinary, entry, """static __attribute__((noinline)) void nv_call(void)
{
    struct nv_range spans[9];
    int words = 0;""")
    body = replace(body, "scanner_status = matching;", "NV_INC(templated);\n        scanner_status = matching;")
    body = replace(body, "t = s;", "NV_INC(rewinds);\n                    t = s;")
    body = replace(body, "                m = 0;", """                m = 0;
                words = 0;
                if (r && (token_info(r) < match_token || token_info(r) > end_match_token) &&
                    token_link(r) && token_info(token_link(r)) >= match_token &&
                    token_info(token_link(r)) <= end_match_token) {
                    if (nv_block(token_info(r), &pstack[n], &p, &words)) {
                        r = token_link(r);
                        goto NV_BOUND;
                    }
                    NV_INC(refused);
                }""")
    need(body.count("get_token();") == 2, "Scanner layout changed")
    body = body.replace("get_token();", "NV_INC(scanned); nv_scan_token();")
    body, copies = re.subn(r"^([ \t]*)((?:fast_)?store_new_token\()",
                           r"\1++words; NV_INC(copies);\n\1\2", body, flags=re.M)
    need(copies == 4, "Argument construction changed")
    body = replace(body, "                    unbalance = 1;", """                    if (s == r && !m && token_info(r) >= match_token &&
                        token_info(r) <= end_match_token) {
                        if (nv_block(0, &pstack[n], &p, &words)) {
                            unbalance = 0;
                            goto NV_BOUND;
                        }
                        NV_INC(refused);
                    }
                    unbalance = 1;""")
    body = replace(body, "pstack[n] = token_link(p);\n                    free_avail(p);",
                   """pstack[n] = token_link(p);
                    free_avail(p);
                    p = rbrace_ptr;
                    words -= 2;""")
    body = replace(body, "                incr(n);", """              NV_BOUND:
                NV_CHECK(words >= 0 && n < 9);
                spans[n] = (struct nv_range){words ? p : null, words};
                incr(n);""")
    body = replace(body, "    while ((istate == token_list)", """    else NV_INC(simple);
    while ((istate == token_list)""")
    store = "param_stack[param_ptr + m] = pstack[m];"
    body = replace(body, store, "{ "+store+" nv_publish(param_ptr + m, pstack[m], spans[m]); }")
    body = re.sub(r"\btoken_(info|link)\([rtuv]\)", lambda m:
                  "(NV_INC(template_"+("values" if m[1] == "info" else "links")+"), "+m[0]+")", body)
    return code[:start]+body+"\n"+replace(ordinary, entry, entry+"""
#ifdef NVCP_AUDIT
    extern long cp_macros;
    cp_macros++;
    NV_INC(calls);
#endif
    if (nv_live && nv_safe()) {
        nv_call();
        return;
    }
    NV_INC(guarded);""")


def control(code):
    start = code.index("void main_control(void)\n{")
    loop = code.index("    while (1)", start)
    end = code.index("\n/*tex\n\nWe assume a trailing relax", loop)
    body = replace(code[loop:end], "            get_x_token();",
                   "            if (!nv_expanded()) get_x_token();\n            else NV_INC(main_take);")
    jump = "(jump_table[(abs(mode) + cur_cmd)])();"
    body = replace(body, jump, "NV_INC(execute); "+jump)
    return (code[:start]+"static __attribute__((noinline)) void nv_control(void)\n{\n    NV_INC(control);\n"+body+
            code[start:loop]+"    if (nv_live) { nv_control(); return; }\n"+code[loop:])


def hooks(unit, code, audit):
    if unit == "tex/texfileio.c":
        code = old.previous.hooks(unit, code, audit)
        header = "static gzFile gz_fmtfile = NULL;"
        code = replace(code, header, header+f'\n#define NV_DECODER_PATH "{DECODER}"\n#include "arena_inflate.h"')
        open_file = '        gz_fmtfile = gzdopen(fileno(*f), "rb" COMPRESSION);'
        code = replace(code, open_file, open_file+"\n        if (gz_fmtfile) nv_open_format(fileno(*f), callbackid);")
        read = "    if (gzread(gz_fmtfile,"
        code = replace(code, read, """    if (nv_fmt.data) {
        nv_read_format(p, item_size, nitems);
        return;
    }
"""+read)
        return replace(code, "    gzclose(gz_fmtfile);", "    gzclose(gz_fmtfile);\n    nv_close_format();")
    header = '#include "ptexlib.h"\n#include "arena.h"'
    if unit in ("tex/expand.c", "tex/maincontrol.c"):
        header += '\n#include "arena_scan.h"'
        code = macro(code) if unit == "tex/expand.c" else control(code)
    elif unit == "tex/mainbody.c":
        header += '\n#include "arena.inc"'
        line = "    buffer = xmallocarray(packed_ASCII_code,"
        code = replace(code, line, "    nv_start();\n"+line)
    elif unit == "tex/textoken.c":
        code = replace(code, "        if (!get_next_file())", """        extern int project_first;
        extern void project_bootstrap(void);
        if (project_first && iindex == 1 && in_open == 1) project_bootstrap();
        if (!get_next_file())""")
        if audit:
            line = "    register halfword t = token_info(iloc);"
            code = replace(code, line, "    NV_INC(ordinary);\n"+line)
    elif unit == "tex/inputstack.c":
        if audit:
            line = "    token_type = (unsigned char) t;"
            code = replace(code, line, line+"\n    if (t == parameter) NV_INC(parameters);")
        code = replace(code, "flush_list(param_stack[param_ptr]);", "nv_return(param_ptr);")
    return replace(code, '#include "ptexlib.h"', header)


def rust_object(work, audit):
    target = work/"arena.o"
    flags = ["--cfg", "arena_audit"] if audit else []
    subprocess.run(["rustc", "--edition=2021", "--crate-type=lib", "--emit=obj",
                    "-C", "panic=abort", "-C", "opt-level=2", *flags, "-", "-o", target],
                   input=(ROOT/FILES[1]).read_bytes(), check=True)
    symbols = subprocess.check_output(["nm", "-u", target], text=True)
    need(all(line.split()[-1] in {"calloc", "free", "memcpy", "memset", "memmove"}
             for line in symbols.splitlines()), "Unexpected Rust symbol: "+symbols)
    return target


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
    shutil.copyfile(exe, out/"erased")
    (out/"erased").chmod(0o755)
    sources = twins/"source"/prior.DIRECTORY
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        archive = work/"libluatex.a"
        shutil.copyfile(cwd/archive.name, archive)
        members = subprocess.check_output(["ar", "t", archive], text=True).splitlines()
        objects = [rust_object(work, audit)]
        need(set(UNITS) <= set(prior.token_sources(sources)), "Changed readers")
        for unit in (*PIN, *UNITS):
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
                  audit=audit, erased=native.sha(out/"erased"), binary=native.sha(exe), ledger=native.sha(ledger))
    (out/"build.json").write_text(json.dumps(report))
    verify(twins, out)
    print("Arena", "audit" if audit else "ordinary", report["binary"])


if __name__ == "__main__":
    parser = prior.argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audit", action="store_true")
    args = parser.parse_args()
    build(args.twins.resolve(), args.output, args.audit)
