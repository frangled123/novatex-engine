#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Native Windows ARM64 feasibility check using the distribution, not the source twins."""

import subprocess
import sys

if __package__:
    from . import bench, build_twins as native, check_platform, check_twins
    from . import windows_msys as msys, windows_process
else:
    import bench
    import build_twins as native
    import check_platform
    import check_twins
    import windows_msys as msys
    import windows_process


def run(root):
    arch = check_platform.architectures(bench.executable("lualatex"))
    if arch["host"] != "arm64" or arch["tex"] != "x64":
        raise RuntimeError("Expected the independent x64 control on ARM64")
    print("Installed control", arch, flush=True)
    msys.evidence(root)
    base = msys.prepare(root, [msys.PACKAGE])
    folder = base / msys.ARM_DIR / "bin"
    settings, configs = msys.isolate(root, folder)
    bench.ENV.update(settings)
    record = dict(source="MSYS2 package only", control=arch, texmf_cnf_sha256=configs,
                  programs={}, inputs={})
    paths = {}
    for key, name in zip(native.PROGRAMS, ("luahbtex.exe", "lualatex.exe")):
        exe = folder / name
        data = record["programs"][name] = windows_process.observe(exe, "arm64", root, folder, bench.ENV)
        version = subprocess.check_output([exe, "--version"], env=bench.ENV, text=True).splitlines()[0]
        if not version.startswith("This is LuaHBTeX, Version "):
            raise RuntimeError("Unexpected TeX engine")
        print("MSYS2 ARM64 package", name, version, data["sha256"], flush=True)
        data["version"] = version
        paths[key] = (str(exe), "--progname=lualatex", "--fmt=lualatex")
    subprocess.run([paths["reference"][0], *native.FORMAT_ARGS], cwd=root / "formats",
                   env=bench.ENV, check=True, timeout=180)
    fmt = root / "formats/lualatex.fmt"
    record["format_sha256"] = native.sha(fmt)
    print("Package format", record["format_sha256"], flush=True)
    record["lookup"] = check_twins.probe(root, paths)
    for name in ("core", "refs", "math", "drawing", "cjk"):
        case = bench.measure(name, paths, 1, 1, 120)
        if case["failures"]:
            raise RuntimeError(f"Package PDF mismatch {name} {case['failures']}")
        a, b = (case["results"][role]["samples"][0] for role in paths)
        check_twins.check_pair(a, b, case["manifests"], record["format_sha256"], name)
        record["inputs"][name] = case
        print("Package native PDF", name, len(a["pages"]), "pages", a["passes"], "passes",
              a["manifest_sha256"], flush=True)
    if native.sha(fmt) != record["format_sha256"]:
        raise RuntimeError("Package format changed")
    bench.save_report(record, root / "package.json")
    print("Verified ARM64 distribution only", native.sha(root / "package.json"), flush=True)


if __name__ == "__main__":
    if sys.platform != "win32":
        sys.exit("Requires Windows on ARM64")
    run(native.destination(native.ROOT / "out/arm-package"))
