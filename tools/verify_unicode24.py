#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Use the pinned LPeg compiler and matcher, including deliberately dirty tree memory."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

if __package__:
    from . import build_native24 as build, verify_boot
else:
    import build_native24 as build
    import verify_boot

v, need = build.boot.v, build.need
PROBE = r"""
#include "lualib.h"
const unsigned char nv_blob[] = {0};
int main(void) {
  lua_State *L = luaL_newstate();
  if (!L) return 1;
  luaL_openlibs(L);
  luaL_requiref(L,"lpeg",luaopen_lpeg,1);
  lua_pop(L,1);
  if (luaL_dostring(L,
    "local f=tonumber; assert(f('00ABCD',16)==43981 and f('00ABCD',16,{})==43981 and f('ab',16)==171 "
    "and f(' A ',16)==10 and f('F'..string.char(0),16)==nil and f('101',2)==5 "
    "and f('1234567',16)==19088743 and not pcall(f,{},16)); "
    "local seen=0; debug.sethook(function() seen=seen+1 end,'cr'); "
    "assert(f('FFFF',16)==65535); debug.sethook(); assert(seen>0); "
    "tonumber=function() return 11 end; assert(tonumber('FF',16)==11); tonumber=f; "
    "local p=lpeg.P'0041;LATIN CAPITAL LETTER A;' * lpeg.Cp() * lpeg.Carg(1); "
    "local n,v=p:match('0041;LATIN CAPITAL LETTER A;Lu',1,77); "
    "assert(n==29 and v==77); return p")) {
    fprintf(stderr,"%s\n",lua_tostring(L,-1)); return 2;
  }
  Pattern *p = getpattern(L,1);
  Instruction *copy = malloc(sizeof(*copy)*p->codesize);
  if (!copy) return 3;
  memcpy(copy,p->code,sizeof(*copy)*p->codesize);
  int cp=0, arg=0;
  for (int i=0; i<p->codesize; i+=sizei(copy+i)) {
    if (copy[i].i.code != IFullCapture) continue;
    if (getkind(copy+i) == Cposition) {
      if (getoff(copy+i) || (unsigned short)copy[i].i.key != EXPECTED_KEY) return 4;
      cp++;
    } else if (getkind(copy+i) == Carg) arg++;
    else continue;
    copy[i].i.key ^= 1;
    if (nv_same_program(p->code,p->codesize,(const unsigned char *)copy)) return 5;
    copy[i].i.key ^= 1;
  }
  if (!nv_same_program(p->code,p->codesize,(const unsigned char *)copy) || cp!=1 || arg!=1) return 6;
  printf("Cp %04x position 29 Carg 77 strict\n",EXPECTED_KEY);
  free(copy);
  lua_close(L);
  return 0;
}
"""


def probe(twins, out, asan):
    reports = []
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        build.boot.header(work/"boot_tables.h", "rule", "words,program,positions,count,capacity",
                          [[0]*5], "#define NV_SUBJECT_SIZE 0\n")
        flags = ["-fsanitize=address", "-fno-omit-frame-pointer", "-no-pie"] if asan else []
        objects = []
        for name in ("lbaselib", "ldo"):
            cwd, cc, code = build.vm_source(twins, name)
            objects.append(work/(name+".o"))
            subprocess.run([*cc, *flags, "-x", "c", "-c", "-", "-o", objects[-1]], input=code.encode(),
                           cwd=cwd, check=True)
        for restored, poison in ((False, 0xbebe), (True, 0), (True, 0xbebe)):
            cwd, cc, code = build.vm_source(twins, "lpeg")
            code = build.replace(code, "  tree->cap = cap;\n  sib1(tree)->tag = TTrue;",
                                 f"  tree->cap = cap;\n  tree->key = {poison};\n  sib1(tree)->tag = TTrue;")
            if not restored:
                code = build.replace(code, "newemptycap(L, Cposition)->key = 0;", "newemptycap(L, Cposition);")
            exe = work/"probe"
            subprocess.run([*cc, *flags, "-I", work, f"-DEXPECTED_KEY={0 if restored else poison}",
                            "-x", "c", "-", "-x", "none", *objects, build.boot.prior.library(twins),
                            "-lm", "-ldl", "-o", exe], input=(code+PROBE).encode(), cwd=cwd, check=True)
            result = subprocess.check_output([exe], env=dict(os.environ, NOVATEX_UNICODE="1"),
                                             text=True, timeout=30)
            reports.append([restored, poison, result.strip()])
    return reports


def conversions(raw):
    line, = [s for s in raw.splitlines() if s.startswith(b"NVUNICODE ")]
    hits, slow = map(int, line.split()[1:])
    need(min(hits, slow) > 0, "Missing actual conversions or fallback")
    return [hits, slow]


def check(args):
    directory, twins = args.checkpoint.resolve(), args.twins.resolve()
    info = build.verify(twins, directory)
    need(info["audit"], "Need audit build")
    out = build.native.destination(args.output)
    report = dict(binary=info["binary"], rows={})
    for kind in ["ordinary", "asan"]:
        report[kind] = probe(twins, out, kind == "asan")
        print(kind, report[kind], flush=True)
    with v.lab.lab(args, out) as (work, setup, trees):
        live = work/"current"
        files = {"main.tex": r"""\documentclass{article}
\usepackage{fontspec,unicode-math}
\setmainfont[Ligatures=TeX]{Latin Modern Roman}
\setmathfont{Latin Modern Math}
\begin{document}
\directlua{assert(font.getfont(font.current()))
  luatexbase.add_to_callback('pre_linebreak_filter',function(h) return h end,'test')}
office AV --- é é \textit{affinity} \(\sum_{k=1}^3 k^2\)
\end{document}""".encode()}
        v.measure(setup, trees, live, "main.tex", files)
        v.lab.reset(live)
        ref, original = v.measure(setup, trees, live, "main.tex", files)
        v.lab.reset(live)
        for mode, boot in (("0", "0"), ("invalid", "0"), ("1", "0"), ("1", "1")):
            def execute(command, folder, env, stem, inputs):
                flags = dict(env, NOVATEX_UNICODE=mode, NOVATEX_BOOT=boot)
                sample, raw, end = v.study.execute(command, folder, flags, stem)
                lines = [s for s in raw.splitlines() if s.startswith(b"NVUNICODE ")]
                need(len(lines) == int(mode == "1") and
                     (b"NovaTeX Unicode fallback" in raw) == (mode == "invalid"), "Wrong VM mode")
                if lines:
                    sample["counts"] = conversions(raw)
                if boot == "1":
                    verify_boot.decode(raw)
                return sample, raw, end
            _, row = v.measure(dict(setup, stock=directory/"checkpoint", executor=execute),
                               trees, live, "main.tex", files, ref=ref)
            need(row["bytes"] == "identical" and row["evidence"] == original["evidence"], "VM drift")
            report["rows"][mode+"-"+boot] = [row["evidence"], row["passes"],
                                             [s.get("counts") for s in row["samples"]]]
            print(mode, boot, row["bytes"], report["rows"][mode+"-"+boot][-1], flush=True)
            v.lab.reset(live)
    (out/"unicode.json").write_text(json.dumps(report, indent=1)+"\n")


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.add_argument("--checkpoint", type=Path, required=True)
    check(parser.parse_args())
