#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Relink the reviewed O2 twin with one numbered token store and its consumers."""
import re
import sys

if __package__:
    from . import build_kernel as kernel
else:
    import build_kernel as kernel

FILES = ("engine/v3store.h", "engine/v3plan.h", "engine/v3execute.h", "tools/build_vthree.py")
replace, need = kernel.replace, kernel.need
LEVELS = ("store", "plan", "run")


def matcher(code):
    # Generate the new owner from the pinned matcher, including its overlap
    # logic, tracing, stack guards, runaway cleanup and diagnostic locations.
    entry = "void macro_call(void)\n{"
    pos = code.index(entry)
    body = code[code.index("    /*tex current node in the macro's token list */", pos):]
    body = """static __attribute__((noinline)) void v31_match(void)
{
    struct v31_extent spans[9];
    int words = 0;
    V31(calls, 1);
""" + body
    body = replace(body, "    halfword q;", "")
    body = replace(body, "    r = token_link(ref_count);", """    int simple = 0, v31_no_pattern = 0;
    const struct v31_shape *shape = v31_shapes ? v31_plan(ref_count) : NULL;
    if (shape) {
        r = shape->pattern;
        v31_no_pattern = r == shape->end;
        simple = !shape->prefix && !shape->delimited;
        if (v31_no_pattern) V31P(zero, 1);
        else if (simple) V31P(simple, 1);
        else V31P(general, 1);
    } else r = token_link(ref_count);""")
    body = replace(body, "if (token_info(r) == protected_token)", "if (!shape && token_info(r) == protected_token)")
    body = replace(body, "    if (token_info(r) != end_match_token) {",
                   "    if (!v31_no_pattern && (shape || token_info(r) != end_match_token)) {")
    body = replace(body, "if ((token_info(r) >= end_match_token)\n                || (token_info(r) < match_token))",
                   "if (!simple && (token_info(r) >= end_match_token || token_info(r) < match_token))")
    body = replace(body, "                m = 0;", "                m = words = 0;")
    body = replace(body, "\n            get_token();", """
            if (v31_level == 3) {
                halfword stop = token_info(r);
                int flat = s && s == r && (stop < match_token || stop > end_match_token);
                v31_scan(flat ? &p : NULL, &words, stop, &m);
            } else get_token();""")
    body = replace(body, "\n                        get_token();", """
                        if (v31_level == 3) v31_scan(&p, &words, par_token, NULL);
                        else get_token();""")
    body, n = re.subn(r"^([ \t]*)(?:fast_)?store_new_token\((.+)\);$",
                      r"\1p = v31_append(p, \2); ++words;", body, flags=re.M)
    need(n == 4, "Unexpected argument writer")
    body = replace(body, "pstack[n] = token_link(p);\n                    free_avail(p);",
                   """pstack[n] = token_link(p);
                    free_avail(p);
                    words -= 2;
                    p = rbrace_ptr;
                    V31(blocks, 1);""")
    body = replace(body, "                incr(n);", """                NV_CHECK(n < 9 && words >= 0);
                spans[n] = (struct v31_extent){words ? p : null, words};
                incr(n);""")
    body = replace(body, "param_stack[param_ptr + m] = pstack[m];",
                   "v31_install(param_ptr + m, pstack[m], spans[m]);")
    original = replace(code[pos:], "    if (nv_fused) {", """    if (v31_level) {
        if (nv_safe()) { v31_match(); return; }
        V31(guard, 1);
    }
    if (nv_fused) {""")
    return code[:pos] + body + "\n" + original


def patch(unit, code):
    if unit not in ("tex/mainbody.c", "tex/textoken.c", "tex/inputstack.c", "tex/expand.c"):
        return code
    if unit == "tex/expand.c":
        code = replace(code, '#include "fused24.h"',
                       '#include "fused24.h"\n#define V31_OWNER\n#include "v3store.h"')
        code = replace(code, "    if (nv_fused && nv_chain24()) return;",
                       """    if (v31_level == 3 && v31_dispatch()) return;
    if (nv_fused && nv_chain24()) return;""")
        code = replace(code, "        expand();\n        get_next();\n   }", """        expand();
        halfword value31;
        if (v31_level == 3 && v31_take(&value31, NULL)) V31E(resumed, 1);
        else get_next();
   }""")
        return matcher(code)
    code = replace(code, '#include "arena.h"', '#include "arena.h"\n#include "v3store.h"')
    if unit == "tex/mainbody.c":
        return replace(code, "    nv_start24();", "    nv_start24();\n    v31_start();")
    if unit == "tex/inputstack.c":
        return replace(code, "nv_return(param_ptr);",
                       """if (v31_slots && v31_slots[param_ptr].count) v31_pop(param_ptr);
                    else nv_return(param_ptr);""")
    code = replace(code, "void flush_list(halfword p)\n{", "void flush_list(halfword p)\n{\n    v31_forget(p);")
    resize = "fixmemcast(realloc(fixmem, sizeof(smemory_word) * (fix_mem_max + t + 1)))"
    return replace(code, resize, "v31_level ? v31_grow((size_t)fix_mem_max + t + 1) : "+resize)


if __name__ == "__main__":
    p = kernel.boot.v.lab.arguments()
    p.add_argument("--audit", action="store_true")
    kernel.build(p.parse_args(), sys.modules[__name__])
