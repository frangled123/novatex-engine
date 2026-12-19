#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Check live Lua slots, including holes, metamethods, GC and font callbacks."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

if __package__:
    from . import build_lookup as module, kernel_trials as trials
else:
    import build_lookup as module
    import kernel_trials as trials

build, v, need = module.kernel, trials.probe.v, module.kernel.need
LOOKUP = dict(trials.bench.BULK, NOVATEX_LOOKUP="1")
PROBE = r"""
#include "lauxlib.h"
#include "lualib.h"
int main(void) {
    nv_lookup_start28();
    for (int job = 0; job < 3; ++job) {
        lua_State *L = luaL_newstate();
        if (!L) return 3;
        luaL_openlibs(L);
        if (luaL_dostring(L,
            "assert(isolated==nil); isolated=1; local t,w,r={},0,0; "
            "setmetatable(t,{__index=function(t,k) r=r+1; return k end,"
            "__newindex=function(t,k,v) w=w+1; rawset(t,k,v) end}); "
            "for i=1,10000 do t[i]=i; t['field'..i]=i end; assert(w==20000); "
            "for i=1,10000 do assert(t[i]==i and t['field'..i]==i); t[i]=i*2 end; "
            "t[2]=nil; t.field1=nil; collectgarbage(); assert(t[2]==2 and t.field1=='field1'); "
            "t[2.0]=3; t.field1=7; assert(t[2]==3 and t.field1==7 and w==20002 and r==2); "
            "local k=('name'):rep(100); t[k]=4; assert(t[k]==4); t[-1]=5; t[-0.0]=6; "
            "assert(t[-1]==5 and t[0]==6 and t[false]==false and t[1.25]==1.25); "
            "assert(not pcall(function() t[0/0]=123 end)); "
            "local c=coroutine.create(function() return setmetatable({},{__index=function() "
            "return coroutine.yield('paused') end}).key end); "
            "local ok,x=coroutine.resume(c); assert(ok and x=='paused'); "
            "ok,x=coroutine.resume(c,19); assert(ok and x==19); "
            "local seen=0;debug.sethook(function() seen=seen+1 end,'',5); "
            "for i=1,100 do t[i]=t[i]+5 end;debug.sethook();assert(seen>0)")) {
            fprintf(stderr,"%s\n",lua_tostring(L,-1)); return 2;
        }
        lua_close(L);
    }
    return 0;
}
"""

SHAPE = r"""\documentclass{article}
\usepackage{fontspec,unicode-math}
\setmainfont[Renderer=HarfBuzz,Ligatures=TeX]{Latin Modern Roman}
\setmathfont{Latin Modern Math}
\begin{document}
\directlua{
  local data = font.getfont(font.current())
  assert(data and data.characters[65])
  local seen = 0
  luatexbase.add_to_callback("pre_linebreak_filter", function(h)
    for n in node.traverse(h) do
      if n.id == node.id("glyph") then seen=seen+1 end
    end
    texio.write_nl("log","SLOT-GLYPHS "..seen)
    return h
  end,"slot-glyph")
}
A relief office --- café, café. AV \textit{affinity}.
A finite sum \(\sum_{i=1}^{4} i^2\).\par
{\addfontfeatures{Ligatures=NoCommon}office --- affinity}\par
\end{document}"""


def decode(raw):
    line, = [s for s in raw.splitlines() if s.startswith(b"NVLOOKUP ")]
    counts = list(map(int, line.split()[1:]))
    need(len(counts) == 8 and min(counts) >= 0 and counts[0] and counts[1] and counts[3] and
         counts[4] and counts[7], "Missing table cases")
    return counts


def standalone(twins, out):
    cwd, cc, code = module.vm_source(twins)
    records = {}
    with tempfile.TemporaryDirectory(dir=out) as work:
        exe = Path(work)/"test"
        for name, flags in (("ordinary", []), ("sanitized", ["-fsanitize=address,undefined",
                                                             "-fno-omit-frame-pointer", "-no-pie"])):
            subprocess.run([*cc, *flags, "-DNVCP_AUDIT", "-x", "c", "-", "-x", "none",
                            build.boot.prior.library(twins), "-lm", "-ldl", "-o", exe],
                           input=(code+PROBE).encode(), cwd=cwd, check=True)
            p = subprocess.run([exe], capture_output=True, check=True, timeout=30,
                               env=dict(os.environ, NOVATEX_LOOKUP="1", UBSAN_OPTIONS="halt_on_error=1"))
            records[name] = decode(p.stderr)
    return records


def run(args):
    twins, root = args.twins.resolve(), args.checkpoint.resolve()
    version = build.verify(twins, root, module)
    out = build.native.destination(args.output)
    report = dict(binary=version["binary"], stock=version["erased"], rows=[], complete=False)
    if version["audit"]:
        report["vm"] = standalone(twins, out)
    cases = {"shape": SHAPE.encode(), "mixed": (v.FIXTURES/"startup/mixed.tex").read_bytes()}
    cases.update({k: (v.FIXTURES/f"cases/{k}.tex").read_bytes() for k in ("math", "lua", "drawing", "cjk")})
    with v.lab.lab(args, out) as (work, setup, trees):
        live = work/"current"
        for key, source in cases.items():
            files = {"main.tex": source}
            if key == "shape":
                v.measure(setup, trees, live, "main.tex", files)
                v.lab.reset(live)
            ref, stock = v.measure(setup, trees, live, "main.tex", files)

            def glyphs():
                return [int(s.split()[1]) for s in (live/"main.log").read_text(errors="replace").splitlines()
                        if s.startswith("SLOT-GLYPHS ")]
            marks = glyphs()
            if key == "shape":
                need(len(marks) >= 2 and 0 < marks[0] < marks[-1], "Missing paragraph observations")
            v.lab.reset(live)
            for mode in (("1", "0", "invalid") if key == "shape" else ("1",)):
                counts = []

                def execute(command, folder, env, stem, inputs):
                    flags = dict(LOOKUP, NOVATEX_LOOKUP=mode)
                    sample, raw, end = v.study.execute(command, folder, env | flags, stem)
                    trace = version["audit"] and mode == "1"
                    why = [l.decode() for l in raw.splitlines() if l.startswith(b"NovaTeX ")]
                    expected = ["NovaTeX lookup fallback unsupported-mode-or-vm"] if mode == "invalid" else []
                    need((b"NVLOOKUP " in raw) == trace and why == expected, "Lookup dispatch")
                    counts.append(decode(raw) if trace else None)
                    return sample, raw, end

                _, row = v.measure(dict(setup, stock=root/"checkpoint", executor=execute), trees, live,
                                   "main.tex", files, ref=ref)
                need(row["bytes"] == "identical" and row["evidence"] == stock["evidence"] and
                     len(counts) == stock["passes"] and glyphs() == marks, "VM or shaping drift")
                report["rows"].append([key, mode, stock["pdf_sha256"], stock["evidence"], marks, counts])
                print(key, mode, counts[0], flush=True)
                v.lab.reset(live)
                trials.f.study.save(out/"lookup.json", report)
    need(version == build.verify(twins, root, module), "Engine drift")
    report["complete"] = True
    (out/"lookup.json").write_text(json.dumps(report, indent=1)+"\n")


if __name__ == "__main__":
    p = v.lab.arguments()
    p.add_argument("--checkpoint", type=Path, required=True)
    run(p.parse_args())
