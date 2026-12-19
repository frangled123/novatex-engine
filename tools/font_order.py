#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Check packed font identity separately from the strict raw-cache comparison."""
import json
from pathlib import Path
import re
import subprocess
import tempfile

if __package__:
    from . import arena_cold, build_boot as build
else:
    import arena_cold
    import build_boot as build

v, need = build.v, build.need


def save(out, generated, hashes):
    for name, data in generated.items():
        if "xitsmath" in name:
            (out/(hashes[name][:12]+"-"+Path(name).name)).write_bytes(data)


def stripped(twins, work):
    # Use the exact compiler and dump flags of the reviewed installation.
    # Input is only parsed in source mode. Do not run even freshly compiled data.
    compiler = work/"strip"
    code = build.replace((build.ROOT/"engine/boot_compile.c").read_text(), "stdout, 0", "stdout, 1")
    subprocess.run(["gcc", "-O2", "-I", twins/"source/libs/lua53/lua53-src/src", "-x", "c", "-",
                    "-x", "none", build.prior.library(twins), "-lm", "-ldl", "-o", compiler],
                   input=code.encode(), check=True)
    return compiler


def analyze(work, setup, trees, tool, raw):
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        folder = Path(tmp)
        (folder/"font-data.txt").write_bytes(raw)
        (folder/"unpack.lua").write_bytes((build.ROOT/"tools/unpack_tables.lua").read_bytes())
        (folder/"main.tex").write_bytes(br"""\documentclass{article}
\begin{document}
\directlua{dofile("unpack.lua")}
Check.
\end{document}""")
        proc = subprocess.run(v.common.command(setup["stock"]), cwd=folder, env=trees.arms["B"],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)
        need(not proc.returncode, proc.stdout[-800:].decode(errors="replace"))
        counts, = re.findall(rb"NVUNPACK (\d+ \d+ \d+ \d+)", proc.stdout)
        return [build.digest(subprocess.check_output([tool], input=raw)),
                build.native.sha(folder/"unpacked.txt"), list(map(int, counts.split()))]


def inspect(args):
    cold = json.loads((args.output/"cold.json").read_text())
    rows = cold["rows"]
    need(cold["complete"] and cold["key"] == "bulletin" and len(rows) == 8 and
         len({r["pdf"] for r in rows}) == 1 and all([s[2:] for s in r["order"]] ==
            [s[2:] for s in rows[0]["order"]] for r in rows),
         "Different cold delivery")
    report = dict(engine=cold["engine"]["binary"], revision=cold["revision"], pdf=rows[0]["pdf"],
                  rounds=[], by_source={})
    with v.lab.lab(args, args.output.resolve()) as (work, setup, trees):
        tool = stripped(args.twins.resolve(), work)
        for r in rows:
            by_name = {}
            for path, digest in r["generated"].items():
                if "xitsmath" not in path or not path.endswith(".lua"):
                    continue
                name = Path(path).name
                if digest not in report["by_source"]:
                    source = (args.output/(digest[:12]+"-"+name)).read_bytes()
                    need(build.digest(source) == digest, "Different packed data")
                    result = analyze(work, setup, trees, tool, source)
                    report["by_source"][digest] = result
                    print(name, digest[:12], result[1][:12], result[2], flush=True)
                need(report["by_source"][digest][0] == r["generated"][path[:-1]+"c"],
                     "Fresh source does not explain compiled cache")
                by_name[name] = digest
            need(len(by_name) == 2, "Lost font pair")
            report["rounds"].append([r["arm"], r["proof"], by_name, r["changed"], r["order"]])
    for name in report["rounds"][0][2]:
        need(len({report["by_source"][r[2][name]][1] for r in report["rounds"]}) == 1,
             "Unpacked font graph differs")
    (args.output/"fonts.json").write_text(json.dumps(report, separators=(",", ":"))+"\n")


if __name__ == "__main__":
    parser = v.lab.arguments()
    for name in ("ams", "manuals", "guides", "checkpoint"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--inspect", action="store_true")
    args = parser.parse_args()
    args.only = "bulletin"
    if not args.inspect:
        arena_cold.run(args, save)
    inspect(args)
