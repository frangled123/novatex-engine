#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Fuse one-frame argument binding with the upstream template and execution loops."""
import sys

if __package__:
    from . import build_kernel as kernel
else:
    import build_kernel as kernel

FILES = ("engine/arguments.h", "tools/build_arguments.py")
replace = kernel.replace


def patch(unit, code):
    if unit == "tex/mainbody.c":
        return replace(code, "    nv_start24();", """    nv_start24();
    extern void nv_after27(void);
    nv_after27();""")
    if unit != "tex/expand.c":
        return code
    fused = (kernel.ROOT/"engine/fused24.h").read_text()
    fused = replace(fused, "        else if (!nv_immediate()) macro_call();", """        else if (nv_once27) {
            NV_COUNT27(nv_direct27++);
            macro_call();
        } else if (!nv_immediate()) {
            NV_COUNT27(nv_retry27++);
            macro_call();
        }""")
    code = replace(code, '#include "fused24.h"', '#include "arguments.h"\n'+fused+
                   '\nvoid nv_after27(void) { nv_arg_start27(nv_fused); }')
    code = replace(code, "    if (nv_fused && nv_chain24()) return;", """    if (nv_arguments27 && nv_expanded()) return;
    if (nv_fused && nv_chain24()) return;""")
    # Only the ordinary scanner. K and its span ownership remain separate.
    start = code.index("void macro_call(void)\n{")
    body = replace(code[start:], "                m = 0;", """                m = 0;
                if (nv_arguments27 && n < 9) {
                    if (nv_argument27(&r, &pstack[n])) {
                        incr(n);
                        continue;
                    }
                    NV_COUNT27(nv_refused27++);
                }""")
    return code[:start]+body


if __name__ == "__main__":
    parser = kernel.boot.v.lab.arguments()
    parser.add_argument("--audit", action="store_true")
    kernel.build(parser.parse_args(), sys.modules[__name__])
