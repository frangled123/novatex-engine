#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Try two native x64 PE builds with MSYS2 build tools on Windows Server."""

import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

if __package__:
    from . import bench, bench_edits, build_twins as native, check_platform, check_twins
else:
    import bench
    import bench_edits
    import build_twins as native
    import check_platform
    import check_twins

MSYS = Path("C:/msys64")
TRIPLE = "x86_64-w64-mingw32"
LINK = "utils/asymptote/LspCpp/third_party/ixwebsocket/Dockerfile"
TARGET = "utils/asymptote/LspCpp/third_party/ixwebsocket/docker/Dockerfile.alpine"
ADAPTER = native.ROOT / "engine/zzip-ucrt.h"
CONTROL = native.ROOT / "tests/zzip_control.c"
ZIP_FLAGS = "--eval=zziplib-src/zzip/plugin.o: private CFLAGS += -include ../../../zzip-ucrt.h"


def script(jobs):
    recipe = native.recipe(jobs)
    recipe[0][1:1] = ["--host=" + TRIPLE, "--build=" + TRIPLE]
    # Use the reference GCC 14 language modes on newer MinGW releases too.
    recipe[0][-2:] = ["CFLAGS=-O0 -std=gnu17", "CXXFLAGS=-O0 -std=gnu++17"]
    # Automake names the target luahbtex$(EXEEXT) on this host.
    recipe[-1][-1] = "luahbtex.exe"
    # Only plugin.o needs the UCRT adapters. Keep the upstream tree intact
    # and run the control on each copy of the library before linking TeX.
    zzip, = [cmd for cmd in recipe if "libs/zziplib" in cmd]
    zzip.insert(-1, ZIP_FLAGS)
    after_zip = recipe.index(zzip) + 1
    recipe[after_zip:after_zip] = [
        ["gcc", "-std=gnu17", "-D_FILE_OFFSET_BITS=64", "-D_LARGEFILE64_SOURCE",
         "-D_LARGEFILE_SOURCE", "-Ilibs/zziplib/include", "../zzip_control.c",
         "libs/zziplib/libzzip.a", "-o", "zzip-control.exe"],
        ["./zzip-control.exe"],
    ]
    extract = "tar -xzf ../texlive-source.tar.gz --strip-components=1 --no-same-owner -C source"
    return "\n".join([
        "set -eu",
        "export PATH=/ucrt64/bin:/usr/bin:/bin",
        "export LC_ALL=C TZ=UTC SOURCE_DATE_EPOCH=1735689600 CC=gcc CXX=g++",
        "gcc --version", "g++ --version", "make --version",
        'test "$(gcc -dumpmachine)" = ' + TRIPLE,
        "mkdir source bin",
        # MSYS2 emulates a symlink by copying its target. This link precedes
        # its target in the pinned tarball. Stage that file, then extract all.
        extract + " --wildcards '*/" + TARGET + "'",
        extract,
        "cmp source/" + LINK + " source/" + TARGET,
        "for role in reference candidate; do",
        '  mkdir "$role"',
        '  cd "$role"',
        *('  echo ' + shlex.quote(shlex.join(args)) + '\n  ' + shlex.join(args)
          + ' >>build.log 2>&1 || { grep -m 15 -Ei "error:|undefined reference" build.log || :;'
            ' tail -n 40 build.log; exit 1; }' for args in recipe),
        '  grep "zziplib callbacks verified" build.log',
        "  test -s texk/web2c/luahbtex.exe",
        "  cd ..",
        "done", "",
    ])


def build(root, pin):
    bash = MSYS / "usr/bin/bash.exe"
    environment = dict(os.environ, MSYSTEM="UCRT64", CHERE_INVOKING="1",
                       MSYS2_PATH_TYPE="minimal")
    packages = ("make", "diffutils", "tar", "gzip", "patch", "mingw-w64-ucrt-x86_64-gcc")
    subprocess.run([bash, "-lc", "pacman -Sy --needed --noconfirm " + " ".join(packages)],
                   env=environment, cwd=root, check=True, timeout=480)
    for path in (ADAPTER, CONTROL):
        shutil.copyfile(path, root / path.name)
        print(path.name, native.sha(path), flush=True)
    (root / "build.sh").write_text(script(4), newline="\n")
    subprocess.run([bash, "-lc", "bash ./build.sh"], env=environment, cwd=root, check=True)
    settings, config = native.runtime(root)
    bench.ENV.update({key: value.replace("\\", "/") for key, value in settings.items()})
    bench.ENV["PATH"] = str(MSYS / "ucrt64/bin") + os.pathsep + bench.ENV["PATH"]
    paths, binaries = {}, {}
    for key, stem in native.PROGRAMS.items():
        web2c = root / key / "texk/web2c"
        # Prefer libtool's real program to a build-tree redirector.
        source = web2c / ".libs/luahbtex.exe"
        if not source.is_file():
            source = web2c / "luahbtex.exe"
        path = root / "bin" / (stem + ".exe")
        shutil.copyfile(source, path)
        if check_platform.pe_arch(path) != "x64" or native.sha(source) != native.sha(path):
            raise RuntimeError("Not a matching x64 PE image")
        version = subprocess.check_output([path, "--version"], env=bench.ENV, text=True).splitlines()[0]
        if f'LuaHBTeX, Version {pin["version"]} (' not in version:
            raise RuntimeError("Wrong engine version")
        print(key, version, native.sha(path), flush=True)
        binaries[key] = native.sha(path)
        paths[key] = (str(path), "--progname=lualatex", "--fmt=lualatex")
    if Path(paths["reference"][0]).samefile(paths["candidate"][0]):
        raise RuntimeError("Shared executable")
    subprocess.run([paths["reference"][0], *native.FORMAT_ARGS], cwd=root / "formats",
                   env=bench.ENV, check=True)
    fmt = native.sha(root / "formats/lualatex.fmt")
    print("Shared format", fmt, flush=True)
    return paths, dict(binaries=binaries, format_sha256=fmt, texmf_cnf_sha256=config,
                       upstream=pin, recipe=script(4), zzip_adapter_sha256=native.sha(ADAPTER))


def verify(root, paths, record):
    record["lookup"] = check_twins.probe(root, paths)
    record["cases"] = []
    for name in bench.NAMES + list(bench.SEMANTICS):
        case = bench.measure(name, paths, 1, 1, 120)
        record["cases"].append(case)
        if case["failures"]:
            raise RuntimeError(f"Native output differences in {name}: {case['failures']}")
        rows = [case["results"][key]["samples"][0] for key in ("reference", "candidate")]
        check_twins.check_pair(*rows, case["manifests"], record["format_sha256"], name)
        print("Windows native pair", name, "passed", flush=True)
    trace = record["edits"] = bench_edits.replay(paths["reference"], 120, 1, root,
                                                 candidate=paths["candidate"])
    if len(trace["steps"]) != 6 or any(row["failures"] for row in [trace["seed"], *trace["steps"]]):
        raise RuntimeError("Windows native edit mismatch")
    for edit in trace["steps"]:
        rows = edit["builds"]
        check_twins.check_pair(rows["clean"], rows["retained"], trace["manifests"],
                               record["format_sha256"], edit["step"])
    for key, command in paths.items():
        if native.sha(Path(command[0])) != record["binaries"][key]:
            raise RuntimeError("Native PE changed")
    if native.sha(root / "formats/lualatex.fmt") != record["format_sha256"]:
        raise RuntimeError("Native format changed")
    print("Windows native pair verified, including six edits")


def main():
    if sys.platform != "win32":
        sys.exit("This probe requires native Windows")
    if check_platform.architectures(bench.executable("lualatex"))["host"] != "x64":
        sys.exit("Only native x64 hosts can run this probe")
    pin = json.loads(native.PIN.read_text())
    native.verify(native.ROOT / "out/texlive-source.tar.gz", pin)
    if not (MSYS / "usr/bin/bash.exe").is_file():
        print("UNSUPPORTED native x64 build: MSYS2 absent. Retain the installed TeX Live path.")
        return
    root = native.destination(native.ROOT / "out/win")
    paths, record = build(root, pin)
    verify(root, paths, record)
    bench.save_report(record, root / "verified.json")


if __name__ == "__main__":
    main()
