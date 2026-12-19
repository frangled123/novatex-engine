#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Source changes, debug names and an actual Unicode data replacement."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
from time import monotonic_ns as clock

if __package__:
    from . import build_boot as build
else:
    import build_boot as build

v, need = build.v, build.need
DUMP = br"""local path = arg[1]
local f,diagnostic = loadfile(path)
local h = assert(io.open("out.bin","wb"))
if f then
  assert(debug.getinfo(f,"S").source == "@" .. path)
  assert(h:write("OK",string.dump(f)))
else
  assert(h:write("FAIL",diagnostic))
end
h:close()
"""


def modules(work, setup, trees, engine):
    rows = {}
    (work/"probe.lua").write_bytes(DUMP)
    for i, (name, stamp) in enumerate(build.MODULES.items()):
        path, = [p for tree in trees.mirrors for p in tree.rglob(name)]
        raw = path.read_bytes()
        need(build.digest(raw) == stamp, "Different module")
        rel = (Path("p"*136)/("q"*138) if i % 2 else Path("."))/("other-"+name)
        (work/rel).parent.mkdir(parents=True, exist_ok=True)
        outcomes = {}
        for case, data in (("original", raw), ("replaced", b"!" + raw[1:]), ("restored", raw)):
            (work/rel).write_bytes(data)
            os.utime(work/rel, (1234567890, 1234567890))
            outcomes[case] = []
            for binary in (setup["stock"], engine):
                target = work/"out.bin"
                if target.exists():
                    target.unlink()
                start = clock()
                subprocess.run([binary, "--luaonly", "probe.lua", rel], cwd=work,
                               env=dict(trees.arms["B"], NOVATEX_BOOT="1"), check=True, timeout=60)
                ns = clock()-start
                value = target.read_bytes()
                need(value.startswith(b"FAIL" if case == "replaced" else b"OK"), "Wrong compilation result")
                outcomes[case].append([build.digest(value), ns])
            need(outcomes[case][0][0] == outcomes[case][1][0], "Debug data or error changed")
        need(outcomes["original"][0][0] == outcomes["restored"][0][0], "Update not observed")
        rows[name] = outcomes
        print(name, "equal prototype, rejection, replacement", flush=True)
    return rows


def unicode(work, setup, trees, engine):
    source = Path(subprocess.check_output(["kpsewhich", "UnicodeData.txt"], cwd=work,
                                          env=trees.arms["B"], text=True).strip())
    raw = source.read_bytes()
    need(build.digest(raw) == build.UCD, "Different Unicode input")
    marker = b"\n0041;LATIN CAPITAL LETTER A;"
    need(raw.count(marker) == 1, "Ambiguous change")
    rows = []
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        folder = Path(tmp)
        env = dict(trees.arms["B"], NOVATEX_BOOT="P")
        for changed in (False, True, False):
            data = raw.replace(marker, b"\n0041;LATIN CAPITAL LETTER Z;") if changed else raw
            local = folder/"UnicodeData.txt"
            local.write_bytes(data)
            os.utime(local, (1234567890, 1234567890))
            (folder/"main.tex").write_bytes(br"\documentclass{article}\begin{document}Scope.\end{document}")
            proof = []
            for binary in (setup["stock"], engine):
                for suffix in ("aux", "log", "fls", "pdf"):
                    (folder/("main."+suffix)).unlink(missing_ok=True)
                before = clock()
                result = subprocess.run(v.common.command(binary), cwd=folder, env=env, capture_output=True,
                                        check=True, timeout=90)
                wall = clock()-before
                stats = [line for line in result.stderr.splitlines() if line.startswith(b"NVBOOT ")]
                proof.append([build.native.sha(folder/"main.pdf"), build.native.sha(folder/"main.fls"),
                              wall, stats[0].decode() if stats else None])
            print("Unicode", changed, proof[-1][-1], flush=True)
            need(proof[0][:2] == proof[1][:2] and proof[-1][-1] ==
                 ("NVBOOT 1 0 0 0 0 4" if changed else "NVBOOT 1 4 489056 0 0 0"), "Wrong Unicode path")
            rows.append(proof)
    return rows


def run(args):
    directory = args.checkpoint.resolve()
    identity = build.verify(args.twins.resolve(), directory)
    need(identity["audit"], "Use audit build")
    out = build.native.destination(args.output)
    with v.lab.lab(args, out) as (work, setup, trees):
        engine = directory/"checkpoint"
        data = dict(modules=modules(work, setup, trees, engine), unicode=unicode(work, setup, trees, engine))
    need(identity == build.verify(args.twins.resolve(), directory), "Engine changed")
    (out/"proof.json").write_text(json.dumps(data))


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.add_argument("--checkpoint", type=Path, required=True)
    run(parser.parse_args())
