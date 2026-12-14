#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""GNU/Linux PC samples from the pinned reference, with no per-call instrumentation."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

if __package__:
    from . import bench, build_twins as native, check_twins
else:
    import bench
    import build_twins as native
    import check_twins

CASES = {"math": bench.CASES / "math.tex", "cjk": bench.CASES / "cjk.tex",
         "micro": native.ROOT / "benchmarks/tokens/micro.tex",
         "survey": native.ROOT / "benchmarks/tokens/survey.tex"}


def relink(build, output, *, profile=False):
    # Preserve the order of the static archives in the Linux web2c target.
    # Do not evaluate commands from a compiler log.
    tree = build / "reference"
    libs = tree / "libs"
    files = [
        "luatexdir/luahbtex-luatex.o", "mplibdir/luahbtex-lmplib.o", "-Wl,--export-dynamic",
        "libluahbtexspecific.a", "libluatex.a", "libff.a", "libluamisc.a", "libluasocket.a",
        "libluaffi.a", "libluaharfbuzz.a", "libluaharfbuzzsubset.a",
        libs / "lua53/.libs/libtexlua53.a", "libmplibcore.a", libs / "zziplib/libzzip.a",
        libs / "libpng/libpng.a", libs / "harfbuzz/libharfbuzz.a", libs / "graphite2/libgraphite2.a",
        libs / "pplib/libpplib.a", libs / "zlib/libz.a", "lib/lib.a",
        tree / "texk/kpathsea/.libs/libkpathsea.a", "libmputil.a", "libunilib.a", "libmd5.a", "-lm",
    ]
    args = ["g++", "-Wreturn-type", "-Wno-write-strings", "-O0"]
    if profile:
        args.append("-pg")
    args.extend(["-o", output, *files, "-nodefaultlibs", "-Wl,-Bstatic", "-lstdc++",
                 "-Wl,-Bdynamic", "-lm", "-lgcc_eh", "-lgcc", "-lc", "-lgcc_eh", "-lgcc"])
    subprocess.run(args, cwd=tree / "texk/web2c", check=True, timeout=90)


def verify_relink(build, out):
    if sys.platform != "linux" or native.CXX != "g++":
        raise RuntimeError("Use the Linux GCC reference")
    paths, record = check_twins.verify_install(build)
    if native.sha(Path(bench.executable("g++"))) != record["toolchain"]["g++"]["sha256"]:
        raise RuntimeError("Changed linker driver")
    settings, configs = native.runtime(build, create=False)
    if configs != record["texmf_cnf_sha256"]:
        raise RuntimeError("Changed TeX configuration")
    (out / "bin").mkdir()
    baseline = out / "bin/relinked"
    relink(build, baseline)
    if native.sha(baseline) != record["binaries"]["reference"]["sha256"]:
        raise RuntimeError("Ordinary relink did not reproduce the reference")
    return paths["reference"], settings, record


def parse(text):
    # Only the flat profile of objects linked without -pg. No invented call counts.
    interval = re.search(r"Each sample counts as ([0-9.]+) seconds", text)
    if not interval or float(interval[1]) <= 0:
        raise RuntimeError("Missing sample interval")
    rows = re.findall(r"(?m)^\s*([\d.]+)\s+[\d.]+\s+([\d.]+)\s+(\S.*)$", text)
    functions = []
    for percent, seconds, name in rows:
        count = round(float(seconds) / float(interval[1]))
        if count:
            functions.append(dict(function=name.strip(), samples=count, percent=float(percent)))
    if not functions:
        raise RuntimeError("No PC samples")
    return dict(period_s=float(interval[1]), functions=functions,
                samples=sum(f["samples"] for f in functions))


def run(build, out, runs):
    reference, settings, record = verify_relink(build, out)
    binary = out / "bin/novatex"
    relink(build, binary, profile=True)
    launcher = str(native.wrapper(out, "candidate", settings))
    profiles = dict(reference_sha256=record["binaries"]["reference"]["sha256"],
                    profiled_sha256=native.sha(binary), runs=runs, cases={})
    for name, source in CASES.items():
        manifests = {}
        rows = []
        samples = []
        for index in range(-1, runs):
            folder = out / f"{name}-{index}"
            folder.mkdir()
            row = bench.compile_document(reference if index < 0 else launcher, source.read_bytes(), folder)
            row.update(bench.fingerprint(folder / "main.pdf", 120))
            row["manifest_sha256"] = bench.measurements.register_inputs(folder, manifests)
            if row["passes"] != 1:
                raise RuntimeError("Expected single-pass samples")
            if rows:
                if bench.differences(rows[0], row):
                    raise RuntimeError(f"Profiling changed {name}")
                check_twins.check_pair(rows[0], row, manifests, record["format_sha256"], name)
                samples.append(folder / "gmon.out")
            rows.append(row)
        result = subprocess.check_output(["gprof", "-bp", binary, *samples], text=True, timeout=180,
                                         env=dict(os.environ, LC_ALL="C"))
        (out / (name + ".txt")).write_text(result)
        data = parse(result)
        profiles["cases"][name] = dict(profile=data, rows=rows, source_sha256=native.sha(source),
                                      manifests=manifests)
        print(name, data["samples"], [(f["function"], f["samples"]) for f in data["functions"][:12]],
              flush=True)
    check_twins.verify_install(build)
    bench.save_report(profiles, out / "samples.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    if args.runs <= 0:
        parser.error("--runs must be positive")
    run(args.twins.resolve(), native.destination(args.output), args.runs)
