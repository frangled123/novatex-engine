#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Integrate one live decoder into the pinned expansion loop and template matcher."""
import sys

if __package__:
    from . import build_kernel as kernel
else:
    import build_kernel as kernel

FILES = ("engine/stream30.h", "tools/build_stream.py")
replace = kernel.replace


def patch(unit, code):
    if unit == "tex/mainbody.c":
        return replace(code, "    nv_start24();", """    nv_start24();
    extern void nv_start30(void);
    nv_start30();""")
    if unit != "tex/expand.c":
        return code
    code = replace(code, '#include "fused24.h"', '#include "fused24.h"\n#include "stream30.h"')
    # Preserve the upstream restart, frozen-endv handling and control loop.
    # cur_tok must not be written for expandable commands.
    code = replace(code, """    if (nv_fused && nv_chain24()) return;
    get_next();""", """    if (nv_fused && nv_chain24()) return;
    halfword value30;
    if (nv_stream30 && nv30_next(&value30, NULL, 0, NULL)) {
        if (cur_cmd <= max_command_cmd) {
            cur_tok = value30;
            NV30(execute, 1);
            return;
        }
        if (cur_cmd >= call_cmd) NV30(call, 1);
        else NV30(expand, 1);
    } else get_next();""")
    start = code.index("void macro_call(void)\n{")
    body = replace(code[start:], "\n            get_token();", """
            if (nv_stream30) {
                halfword stop = token_info(r);
                int flat = s && s == r && (stop < match_token || stop > end_match_token);
                nv30_scan(flat ? &p : NULL, stop, &m);
            } else get_token();""")
    body = replace(body, "\n                        get_token();", """
                        if (nv_stream30) nv30_scan(&p, par_token, NULL);
                        else get_token();""")
    return code[:start]+body


if __name__ == "__main__":
    p = kernel.boot.v.lab.arguments()
    p.add_argument("--audit", action="store_true")
    kernel.build(p.parse_args(), sys.modules[__name__])
