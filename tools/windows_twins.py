#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build separate same-source Windows programs and check their actual execution."""

from dataclasses import dataclass
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

if __package__:
    from . import bench, bench_edits, build_twins as native, check_platform, check_twins
    from . import portable_session, windows_msys, windows_process
else:
    import bench
    import bench_edits
    import build_twins as native
    import check_platform
    import check_twins
    import portable_session
    import windows_msys
    import windows_process

MSYS = Path("C:/msys64")


@dataclass(frozen=True)
class Target:
    arch: str
    prefix: str
    cpu: str
    cc: str
    cxx: str
    packages: tuple

    @property
    def triple(self):
        return self.cpu + "-w64-mingw32"


UCRT = Target("x64", "ucrt64", "x86_64", "gcc", "g++", ("mingw-w64-ucrt-x86_64-gcc",))
ARM = Target("arm64", "clangarm64", "aarch64", "clang", "clang++",
             ("mingw-w64-clang-aarch64-clang", "mingw-w64-clang-aarch64-llvm"))
CONTROL_X64 = Target("x64", "clang64", "x86_64", "clang", "clang++",
                     ("mingw-w64-clang-x86_64-clang", "mingw-w64-clang-x86_64-llvm"))
COMMON = ("make", "diffutils", "tar", "gzip", "patch")
LINK = "utils/asymptote/LspCpp/third_party/ixwebsocket/Dockerfile"
TARGET = "utils/asymptote/LspCpp/third_party/ixwebsocket/docker/Dockerfile.alpine"
ADAPTER = native.ROOT / "engine/zzip-ucrt.h"
CONTROL = native.ROOT / "tests/zzip_control.c"
ZIP_FLAGS = "--eval=zziplib-src/zzip/plugin.o: private CFLAGS += -include ../../../zzip-ucrt.h"


def commands(jobs, target):
    recipe = native.recipe(jobs)
    recipe[0][1:1] = ["--host=" + target.triple, "--build=" + target.triple]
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
        [target.cc, "-std=gnu17", "-D_FILE_OFFSET_BITS=64", "-D_LARGEFILE64_SOURCE",
         "-D_LARGEFILE_SOURCE", "-Ilibs/zziplib/include", "../zzip_control.c",
         "libs/zziplib/libzzip.a", "-o", "zzip-control.exe"],
        ["./zzip-control.exe"],
    ]
    return recipe


def script(jobs, target=UCRT, *, role=None, extract_only=False):
    recipe = commands(jobs, target)
    extract = "tar -xzf ../texlive-source.tar.gz --strip-components=1 --no-same-owner -C source"
    setup = [
        "set -eu",
        f"export PATH=/{target.prefix}/bin:/usr/bin:/bin",
        "export LC_ALL=C TZ=UTC SOURCE_DATE_EPOCH=1735689600",
        f"export CC={target.cc} CXX={target.cxx}",
    ]
    if target.cc == "clang":
        setup += ["export AR=llvm-ar RANLIB=llvm-ranlib NM=llvm-nm",
                  "export lt_cv_deplibs_check_method=pass_all"]
    setup += [
        '"$CC" --version', '"$CXX" --version', "make --version", '"$CC" -dumpmachine',
        'case "$("$CC" -dumpmachine)" in ' + target.triple + '|' + target.cpu +
        '-w64-windows-gnu) ;; *) echo "Unexpected compiler target"; exit 1;; esac',
    ]
    if role is None:
        setup += [
            "mkdir source bin",
            # MSYS2 emulates a symlink by copying its target. This link precedes
            # its target in the pinned tarball. Stage that file, then extract all.
            extract + " --wildcards '*/" + TARGET + "'",
            extract,
            "cmp source/" + LINK + " source/" + TARGET,
        ]
    if extract_only:
        return "\n".join(setup + [""])
    if role not in (None, "reference", "candidate", "emulated"):
        raise ValueError("Unknown object tree")
    return "\n".join(setup + [
        "for role in " + (role or "reference candidate") + "; do",
        '  mkdir "$role"',
        '  cd "$role"',
        *('  echo ' + shlex.quote(shlex.join(args)) + '\n  ' + shlex.join(args)
          + ' >>build.log 2>&1 || { echo "Failed in $role";'
            ' grep -m 15 -Ei "error:|undefined reference|undefined symbol" build.log || :;'
            ' tail -n 40 build.log; exit 1; }' for args in recipe),
        '  grep "zziplib callbacks verified" build.log',
        "  test -s texk/web2c/luahbtex.exe",
        "  cd ..",
        "done", "",
    ])


def configure(root, target):
    if target == ARM:
        return windows_msys.prepare(root, COMMON + ARM.packages + CONTROL_X64.packages)
    bash, environment = windows_msys.shell(MSYS, target.prefix.upper())
    subprocess.run([bash, "-lc", "pacman -Sy --needed --noconfirm " + " ".join(COMMON + target.packages)
                    + " && pacman -Q " + " ".join(COMMON + target.packages)],
                   env=environment, cwd=root, check=True, timeout=480)
    return MSYS


def compile_tree(root, base, target, recipe, filename):
    bash, environment = windows_msys.shell(base, target.prefix.upper())
    (root / filename).write_text(recipe, newline="\n")
    subprocess.run([bash, "-lc", "bash ./" + filename], env=environment, cwd=root, check=True)


def compile_programs(root, base, target):
    for path in (ADAPTER, CONTROL):
        shutil.copyfile(path, root / path.name)
        print(path.name, native.sha(path), flush=True)
    if target == UCRT:
        compile_tree(root, base, target, script(4, target), "build.sh")
        return
    # Avoid racing extraction and do not share a single object, config cache,
    # executable, .fmt or writable font cache between architectures.
    from concurrent.futures import ThreadPoolExecutor
    compile_tree(root, base, target, script(1, target, extract_only=True), "extract.sh")
    tasks = (("reference", ARM, 2), ("candidate", ARM, 1), ("emulated", CONTROL_X64, 1))
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [pool.submit(compile_tree, root, base, spec, script(count, spec, role=role),
                            role + ".sh") for role, spec, count in tasks]
        for job in jobs:
            job.result()


def install(root, base, pin, target):
    control = target == CONTROL_X64
    work = root / "x64" if control else root
    if control:
        (work / "bin").mkdir(parents=True)
    folder = base / target.prefix / "bin"
    compiler = folder / (target.cc + ".exe")
    compiler_version = subprocess.check_output([compiler, "--version"], text=True,
                                               timeout=30).splitlines()[0]
    print("Compiler", compiler_version, native.sha(compiler), flush=True)
    settings, config = windows_msys.isolate(work, folder)
    bench.ENV.update(settings)
    paths, binaries, processes = {}, {}, {}
    roles = {"reference": "luahbtex"} if control else native.PROGRAMS
    for key, stem in roles.items():
        web2c = root / ("emulated" if control else key) / "texk/web2c"
        # Prefer libtool's real program to a build-tree redirector.
        source = web2c / ".libs/luahbtex.exe"
        if not source.is_file():
            source = web2c / "luahbtex.exe"
        path = work / "bin" / (stem + ".exe")
        shutil.copyfile(source, path)
        if check_platform.pe_arch(path) != target.arch or native.sha(source) != native.sha(path):
            raise RuntimeError("Not a matching " + target.arch + " PE image")
        processes[key] = windows_process.observe(path, target.arch, work, folder, bench.ENV)
        version = subprocess.check_output([path, "--version"], env=bench.ENV, text=True).splitlines()[0]
        if f'LuaHBTeX, Version {pin["version"]} (' not in version:
            raise RuntimeError("Wrong engine version")
        print("emulated" if control else key, version, native.sha(path), flush=True)
        binaries[key] = native.sha(path)
        paths[key] = (str(path), "--progname=lualatex", "--fmt=lualatex")
    if not control and Path(paths["reference"][0]).samefile(paths["candidate"][0]):
        raise RuntimeError("Shared executable")
    subprocess.run([paths["reference"][0], *native.FORMAT_ARGS], cwd=work / "formats",
                   env=bench.ENV, check=True, timeout=180)
    fmt = native.sha(work / "formats/lualatex.fmt")
    print("Source format", target.arch, fmt, flush=True)
    return paths, dict(binaries=binaries, format_sha256=fmt, texmf_cnf_sha256=config,
                       processes=processes, upstream=pin, target=target.prefix, triple=target.triple,
                       flags=commands(1, target)[0][-2:], clang_version=compiler_version,
                       compiler_sha256=native.sha(compiler),
                       recipes={p.name: native.sha(p) for p in root.glob("*.sh")},
                       zzip_adapter_sha256=native.sha(ADAPTER)), settings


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
    recovery = root / "recovery"
    recovery.mkdir()
    record["recovery"] = {"manifests": {}, "dpi": 120}
    check_platform.check_fallback(recovery, record["recovery"], paths["candidate"])
    for key, command in paths.items():
        if native.sha(Path(command[0])) != record["binaries"][key]:
            raise RuntimeError("Native PE changed")
    if native.sha(root / "formats/lualatex.fmt") != record["format_sha256"]:
        raise RuntimeError("Native format changed")
    print("Windows native pair verified, including six edits")


def require_toolchain(base, target):
    for path in (base / "usr/bin/bash.exe", base / "usr/bin/make.exe",
                 *(base / target.prefix / "bin" / (name + ".exe") for name in (target.cc, target.cxx))):
        if not path.is_file():
            raise RuntimeError(f"UNSUPPORTED required native {target.arch} build, missing {path.name}")


def main():
    if sys.platform != "win32":
        sys.exit("This probe requires native Windows")
    host = check_platform.architectures(bench.executable("lualatex"))["host"]
    target = {"x64": UCRT, "arm64": ARM}[host]
    pin = json.loads(native.PIN.read_text())
    native.verify(native.ROOT / "out/texlive-source.tar.gz", pin)
    if target == UCRT and not (MSYS / "usr/bin/bash.exe").is_file():
        sys.exit("UNSUPPORTED required native x64 build, MSYS2 absent. Installed TeX is a fallback only.")
    root = native.destination(native.ROOT / "out/win")
    base = configure(root, target)
    require_toolchain(base, target)
    if target == ARM:
        require_toolchain(base, CONTROL_X64)
    compile_programs(root, base, target)
    paths, record, settings = install(root, base, pin, target)
    with windows_process.verify_passes({Path(path[0]): target.arch for path in paths.values()}):
        verify(root, paths, record)
        record["single_use"] = portable_session.exercise(root / "single-use", paths, record, target.arch)
    bench.save_report(record, root / "verified.json")
    print("Verified native", target.arch, native.sha(root / "verified.json"), flush=True)
    if target == ARM:
        if __package__:
            from . import windows_measure
        else:
            import windows_measure
        control, emulated, env = install(root, base, pin, CONTROL_X64)
        emulated["lookup"] = check_twins.probe(root / "x64", control)
        bench.save_report(emulated, root / "x64/verified.json")
        configs = {"arm64": (paths["reference"], record, settings),
                   "x64": (control["reference"], emulated, env)}
        with windows_process.verify_passes({Path(v[0][0]): k for k, v in configs.items()}):
            windows_measure.run(root, configs)


if __name__ == "__main__":
    main()
