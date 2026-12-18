#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Relink the opt-in frame engine without changing the frozen #80 recipe."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

if __package__:
    from . import build_continuation as previous
else:
    import build_continuation as previous

prior, recipe, PIN = previous.prior, previous.recipe, previous.PIN
native, need, ROOT, replace = prior.native, prior.need, prior.ROOT, prior.replace
FILES = ("tools/build_frames.py", "engine/frame_tokens.rs", "engine/frame_tokens.h",
         "engine/frame_tokens.inc", "engine/frame_scan.h", "engine/frame_dispatch.h")


def identity(twins):
    inputs = previous.identity(twins)
    inputs["files"].update({name: native.sha(ROOT/name) for name in FILES})
    return inputs


def verify(twins, out):
    item = json.loads((out/"build.json").read_text())
    need(item["inputs"] == identity(twins) and type(item["audit"]) is bool and
         item["binary"] == native.sha(out/"checkpoint") != item["inputs"]["reference"] and
         item["ledger"] == native.sha(out/"ledger.so"), "Changed frame build")
    return item


def barrier():
    header = (ROOT/"engine/checkpoint_tokens.h").read_text()
    header = replace(header, "uint64_t *cp_reverse", "uint16_t *cp_reverse")
    header = replace(header, "static inline smemory_word *cp_edit",
                     '#include "frame_tokens.h"\nstatic inline smemory_word *cp_edit')
    header = replace(header, "    if (cp_reverse", "    FT_COUNT(barriers);\n    if (cp_reverse")
    header = replace(header, "        cp_span_write(cp_reverse, pos);",
                     "        FT_COUNT(retire), cp_span_write(cp_reverse, pos);")
    header = replace(header, "incr(dyn_used);", "incr(dyn_used); FT_COUNT(allocations);")
    return replace(header, "decr(dyn_used);", "decr(dyn_used); FT_COUNT(released);")


def macro(code):
    start = code.index("void macro_call(void)\n{")
    end = code.index("scanner_status = save_scanner_status;", start)
    body = code[start:end]
    body = replace(body, "    r = token_link(ref_count);", """    r = token_link(ref_count);
    struct ft_cursor ticket = {0, 0};
    if (cp_reverse) ticket = ft_prepare(ref_count, r);""")
    body = replace(body, "cp_enter(ref_count, iloc);", "ft_enter(ticket);")
    body = replace(body, "scanner_status = matching;", "FT_COUNT(arguments);\n        scanner_status = matching;")
    body = replace(body, "t = s;", "FT_COUNT(rescans);\n                    t = s;")
    body = re.sub(r"^(\s*)((?:fast_)?store_new_token\()", r"\1FT_COUNT(copies);\1\2", body, flags=re.M)
    need(body.count("get_token();") == 2, "Expected outer and nested scanners")
    body = body.replace("get_token();", "FT_COUNT(scanned); ft_scan_token();")
    body = replace(body, "                    unbalance = 1;", """                    if (cp_reverse && ft.scan && s == r && m == 0 &&
                        token_info(r) >= match_token && token_info(r) <= end_match_token &&
                        ft_group(&pstack[n], &p)) {
                        unbalance = 0;
                        goto FT_BOUND;
                    }
                    unbalance = 1;""")
    body = replace(body, "                incr(n);", "              FT_BOUND:\n                incr(n);")
    body = re.sub(r"\btoken_(info|link)\(r\)", lambda m:
                  "ft_match(&ticket, ref_count, r, "+str(int(m[1] == "link"))+")", body)
    body = re.sub(r"\btoken_(info|link)\(([tuv])\)", lambda m:
                  "(FT_COUNT(template_"+("values" if m[1] == "info" else "links")+"), "+m[0]+")", body)
    return code[:start]+body+code[end:]


def hooks(unit, code, audit):
    code = previous.hooks(unit, code, audit)
    if unit == "tex/texfileio.c":
        return code
    if unit == "tex/mainbody.c":
        code = replace(code, "\nuint64_t *cp_reverse;", "\nuint16_t *cp_reverse;")
        code = replace(code, '#include "continuation_tokens.inc"', '#include "frame_tokens.inc"')
        code = replace(code, "cp_run_report();", "ft_report();")
        code = replace(code, "    cp_reverse = cp_span_new();", """#ifdef NVCP_AUDIT
    const char *observe = getenv("NOVATEX_FRAME_OBSERVE");
    ft.observe = observe && !strcmp(observe, "1");
#endif
    if (!ft_configure()) goto decline;
    cp_reverse = cp_span_new();""")
    if unit == "tex/expand.c":
        code = macro(code)
        code = replace(code, "  RESTART:\n    get_next();\n    if (cur_cmd <= max_command_cmd)",
                       """  RESTART:
    if (ft.dispatch && cp_reverse && ft_pipeline()) return;
    FT_COUNT(expansion);
    get_next();
    if (cur_cmd <= max_command_cmd)""")
    if unit == "tex/textoken.c":
        code = replace(code, "cp_next(istart, iloc, &word)", "ft_next(&word)")
        code = replace(code, "cp_reverse && token_type == macro &&",
                       "cp_reverse && (token_type == macro || token_type == parameter) &&")
        call = "begin_token_list(param_stack[param_start + cur_chr - 1], parameter);"
        code = replace(code, call, """if (cp_reverse)
                    ft_parameter(param_stack[param_start + cur_chr - 1]);
                else
                    """+call)
        code = replace(code, "        cp_hits++;", "")
        code = replace(code, "        t = token_info(iloc);", "        FT_COUNT(list_reads);\n        t = token_info(iloc);")
        code = replace(code, "incr(dyn_used);", "incr(dyn_used); FT_COUNT(allocations);")
        code = replace(code, "decr(dyn_used);", "decr(dyn_used); FT_COUNT(released);")
    if unit == "tex/inputstack.c":
        code = replace(code, "    token_type = (unsigned char) t;",
                       "    token_type = (unsigned char) t;\n    if (t == parameter) FT_COUNT(parameter_frames);")
    if unit == "tex/maincontrol.c":
        next_token = "        } else {\n            get_x_token();\n        }\n        /*tex\n            Give diagnostic"
        code = replace(code, next_token, next_token.replace("} else {", """} else if (ft.dispatch && cp_reverse && ft_pipeline()) {
            FT_COUNT(main_direct);
        } else {"""))
        command = "(jump_table[(abs(mode) + cur_cmd)])();"
        need(code.count(command) == 2, "Unexpected main and local control")
        code = code.replace(command, "FT_COUNT(execution); "+command)
    header = barrier()
    if unit in ("tex/textoken.c", "tex/expand.c", "tex/maincontrol.c"):
        header += '\n#include "frame_scan.h"\n'
    if unit in ("tex/expand.c", "tex/maincontrol.c"):
        header += '#include "frame_dispatch.h"\n'
    return replace(code, '''#define cp_span_write cp_run_write
#include "checkpoint_tokens.h"
#undef cp_span_write
#include "continuation_tokens.h"''', header)


def rust_object(work, audit):
    target = work/"frames.o"
    flags = ["--cfg", "span_audit"] if audit else []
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
    print("Frames", "audit" if audit else "ordinary", report["binary"])


if __name__ == "__main__":
    parser = prior.argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audit", action="store_true")
    args = parser.parse_args()
    build(args.twins.resolve(), args.output, args.audit)
