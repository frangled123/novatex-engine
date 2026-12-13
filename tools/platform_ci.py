#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Core checks for a single hosted OS. All comparisons stay on this runner."""

import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

if __package__:
    from . import bench, build_twins as native, check_platform
else:
    import bench
    import build_twins as native
    import check_platform

ARCHES = {"aarch64": "arm64", "arm64": "arm64", "x86_64": "x64", "amd64": "x64", "x64": "x64"}


def check_compiler(out, target):
    source = native.ROOT / "tests/platform_control.c"
    if sys.platform == "win32":
        query = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
        installation = subprocess.check_output([query, "-latest", "-products", "*",
                                                "-property", "installationPath"], text=True).strip()
        script = Path(installation) / "Common7/Tools/VsDevCmd.bat"
        binary = out / "target.exe"
        if not script.is_file():
            raise RuntimeError("Missing Visual Studio development environment")
        # Fixed compiler flags. The target name comes only from ARCHES.
        batch = out / "compiler.cmd"
        batch.write_text(f'@call "{script}" -arch={target} -no_logo || exit /b 1\n'
                         f'cl /W4 /WX "{source}" /Fe:target.exe\n')
        subprocess.run([batch], cwd=out, check=True)
    else:
        binary = out / "target"
        subprocess.run([native.CC, "--version"], check=True)
        subprocess.run([native.CC, "-std=c11", "-Wall", "-Wextra", "-Werror", source,
                        "-o", binary], check=True)
    observed = subprocess.check_output([binary], text=True).strip()
    print("C executable target", observed, flush=True)
    if observed != target:
        raise RuntimeError("Unexpected C target")


def preflight(out, expected):
    engine = bench.executable("lualatex")
    arch = check_platform.architectures(engine)
    target = ARCHES[arch["host"]]
    print("System", platform.platform(), platform.python_version(), arch, flush=True)
    if expected != target:
        raise RuntimeError(f"Expected {expected} runner, got {target}")
    if arch["mode"] != "native" and (sys.platform, target) != ("win32", "arm64"):
        raise RuntimeError("Unexpected TeX emulation")
    check_compiler(out, target)
    subprocess.run([engine, "--version"], check=True)
    for name in ("pdfinfo", "pdftotext", "pdftoppm"):
        subprocess.run([name, "-v"], check=True)
    print("PDF readers", bench.pdf_semantics.VERSIONS)
    for name in ("FandolSong-Regular.otf", "XITSMath-Regular.otf", "unicode-math.sty", "tikz.sty"):
        asset = Path(subprocess.check_output(["kpsewhich", name], text=True).strip())
        if not asset.is_file() or asset.name != name:
            raise RuntimeError(f"Missing asset {name}")
        print("TeX dependency", name, native.sha(asset), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--arch", choices=("x64", "arm64"))
    mode.add_argument("--fetch-source", action="store_true")
    args = parser.parse_args()
    if args.fetch_source:
        pin = json.loads(native.PIN.read_text())
        archive = native.ROOT / "out/texlive-source.tar.gz"
        url = "https://codeload.github.com/TeX-Live/texlive-source/tar.gz/" + pin["commit"]
        subprocess.run(["curl", "-fsSL", "--proto", "=https", "--retry", "3",
                        "-o", archive, url], check=True, timeout=300)
        native.verify(archive, pin)
        print("Verified upstream", pin["commit"], pin["archive_sha256"])
        return
    out = native.destination(native.ROOT / "out/platform")
    preflight(out, args.arch)
    checks = [
        ["-m", "unittest", "discover", "-s", "tests", "-v"],
        ["tools/bench.py", "--case", "all", "--candidate", "lualatex", "--output", out / "basic.json"],
        ["tools/bench.py", "--case", "semantics", "--candidate", "lualatex",
         "--output", out / "semantics.json"],
        ["tools/bench_edits.py", "--output", out / "edits.json"],
        ["tools/check_platform.py", "--output", out / "recovery", "--limits"],
    ]
    for command in checks:
        print("Checking", *command, flush=True)
        subprocess.run([sys.executable, *command], cwd=native.ROOT, check=True)
    print("Core checks passed", platform.system(), args.arch, flush=True)


if __name__ == "__main__":
    main()
