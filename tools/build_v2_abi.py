#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile the same Rust object and bulk C declarations with the local host ABI."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
MSVC = {"x86_64-pc-windows-msvc": "x64", "aarch64-pc-windows-msvc": "arm64"}


def host():
    version = subprocess.check_output(["rustc", "-vV"], text=True, timeout=20)
    return next(line.split(": ")[1] for line in version.splitlines() if line.startswith("host: "))


def consumer(out, triple):
    src = ROOT/"engine/v2"
    body = (src/"macro.inc").read_text()
    layout = body[body.index("struct nv2_cell {"):body.index("#define NV2_BUCKETS")]
    (out/"layout.h").write_text("typedef int32_t halfword;\n"
                                "typedef struct { int32_t hhlh, hhrh; } smemory_word;\n"+layout)
    subprocess.run(["rustc", "--edition=2021", "-C", "panic=abort", "-C", "opt-level=2",
                    "--crate-type", "lib", "--emit=obj", src/"arena.rs", "-o", "arena.obj"],
                   cwd=out, check=True, timeout=75)
    main = ROOT/"tests/v2_driver.c"
    if sys.platform == "win32":
        target = MSVC[triple]
        query = Path(os.environ["ProgramFiles(x86)"])/"Microsoft Visual Studio/Installer/vswhere.exe"
        vs = subprocess.check_output([query, "-latest", "-products", "*",
                                      "-property", "installationPath"], text=True, timeout=20).strip()
        script = Path(vs)/"Common7/Tools/VsDevCmd.bat"
        if not vs or not script.is_file():
            raise ValueError("Missing Visual Studio development environment")
        batch = out/"link.cmd"
        batch.write_text(f'@call "{script}" -arch={target} -no_logo || exit /b 1\n'
                         f'cl /nologo /std:c11 /O2 /I. /I"{src.parent}" "{main}" arena.obj /Fe:abi.exe\n')
        subprocess.run([batch], cwd=out, check=True, timeout=90)
    else:
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-I.",
                        "-I", src.parent, main, "arena.obj", "-o", "abi.exe"],
                       cwd=out, check=True, timeout=90)
    return subprocess.check_output([out/"abi.exe"], cwd=out, text=True, timeout=20).strip()


def check(triple):
    tmp = tempfile.TemporaryDirectory()
    try:
        data = consumer(Path(tmp.name), triple)
        if data != "V2 ABI run 160 820 1264":
            raise ValueError("Unexpected context, plan or batch layout")
        print(data, triple, flush=True)
        return data
    finally:
        for i in range(8):
            try:
                tmp.cleanup()
                break
            except OSError as exc:
                if getattr(exc, "winerror", None) not in (5, 32, 145) or i == 7:
                    raise
                time.sleep(.02 * 2**i)


if __name__ == "__main__":
    check(host())
