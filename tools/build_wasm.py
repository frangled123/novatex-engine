#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build the pinned LuaHBTeX as a Worker-only, static wasm32 experiment on Linux."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

if __package__:
    from . import build_twins as native
else:
    import build_twins as native

# Clang 15 renamed main(argc, argv). Emscripten 3.1.6 otherwise emits a
# dangling callMain export and a module without any executable entry point.
FLAGS = ("-Wl,--export-if-defined=__main_argc_argv "
         "-sMODULARIZE=1 -sEXPORT_NAME=createNovaTeX -sENVIRONMENT=worker "
         "-sIMPORTED_MEMORY=1 -sALLOW_MEMORY_GROWTH=0 -sINITIAL_MEMORY=67108864 "
         "-sTOTAL_STACK=4194304 -sFORCE_FILESYSTEM=1 -sEXPORTED_RUNTIME_METHODS=FS,ENV,callMain "
         "-sEXIT_RUNTIME=1")


def recipe(host, jobs):
    configure = [arg for arg in native.CONFIGURE if not arg.startswith(("CFLAGS=", "CXXFLAGS="))]
    # Relink the same objects with a larger fixed memory for format creation.
    article = FLAGS.replace("67108864", "201326592")
    rest = native.LIBS.split()
    rest.remove("zlib")
    return [
        ["../source/configure", "--host=wasm32-unknown-emscripten", "--build=" + host,
         *configure, "CFLAGS=-O1", "CXXFLAGS=-O1"],
        ["make", "recurse", "CONF_SUBDIRS=texk/kpathsea"],
        # web2c links against this archive to decide whether to define NO_DEBUG.
        ["make", "-C", "texk/kpathsea", f"-j{jobs}", "libkpathsea.la"],
        # Emscripten has no host zlib.h. Stage the actual pinned header before
        # libpng caches the z_const probe used by all the following packages.
        ["make", "-C", "libs", "recurse", "CONF_SUBDIRS=zlib"],
        ["make", "-C", "libs/zlib", f"-j{jobs}", "all"],
        ["make", "-C", "libs", "recurse", "CONF_SUBDIRS=" + " ".join(rest)],
        ["make", "-C", "texk", "recurse", "CONF_SUBDIRS=web2c"],
        *(["make", "-C", "libs/" + lib, f"-j{jobs}", "all"] for lib in rest),
        ["make", "-C", "texk/web2c", f"-j{jobs}", "luahbtex_LDFLAGS=" + FLAGS, "luahbtex"],
        ["make", "-C", "texk/web2c", "-W", "luatexdir/luahbtex-luatex.o",
         "luahbtex_LDFLAGS=" + article, "luahbtex"],
    ]


def survey_link(article, mib=512):
    # Same objects. Keep the smaller INITEX and article limits unchanged.
    if mib not in (320, 512):
        raise ValueError("Unexpected survey memory")
    return [part.replace("201326592", str(mib * 1024 * 1024)) for part in article]


def link_modules(root, steps, env):
    # The automake target removes its previous output before every link.
    work = root / "engine"
    directory = work / "texk/web2c"
    assets = {}
    names = ("engine", "format", "survey", "compact")[:len(steps)]
    for prefix, args in zip(names, steps, strict=True):
        native.run_logged(args, work, env, root / "build.log")
        for suffix, source in ((".js", "luahbtex"), (".wasm", "luahbtex.wasm")):
            path = root / (prefix + suffix)
            shutil.copyfile(directory / source, path)
            data = path.read_bytes()
            if (suffix == ".wasm" and not data.startswith(b"\0asm\x01\0\0\0") or
                    suffix == ".js" and not all(mark in data for mark in
                                               (b"createNovaTeX", b"function callMain("))):
                raise RuntimeError("Missing WASM module, worker factory or callMain definition")
            assets[path.name] = native.sha(path)
    return assets


def static_configure(source):
    # These generated libtool scripts contain a bare '=' in the Emscripten
    # shared-library case. Only this static cross build omits those seven lines.
    edits = {}
    for name, count in (("configure", 2), ("libs/lua53/configure", 1), ("libs/pplib/configure", 1),
                        ("texk/kpathsea/configure", 1), ("texk/web2c/configure", 2)):
        path = source / name
        original = path.read_bytes()
        line = b"\n='-fPIC'\n"
        if original.count(line) != count:
            raise ValueError(f"Review changed libtool configuration in {name}")
        before = native.sha(path)
        path.write_bytes(original.replace(line, b"\n"))
        edits[name] = dict(before=before, after=native.sha(path), removed=count)
    return edits


def build(archive, output, jobs, *, compact=False):
    if sys.platform != "linux" or not 1 <= jobs <= 8:
        raise ValueError("Use a Linux cross host and 1 to 8 jobs")
    pin = json.loads(native.PIN.read_text())
    native.verify(archive, pin)
    root = native.destination(output)
    source, work, home = (root / name for name in ("source", "engine", "home"))
    for path in (source, work, home):
        path.mkdir()
    subprocess.run(["tar", "-xzf", archive.resolve(), "--strip-components=1", "--no-same-owner",
                    "-C", source], check=True)
    edits = static_configure(source)
    env = {key: os.environ[key] for key in ("PATH", "EM_LLVM_ROOT", "EM_BINARYEN_ROOT", "EM_NODE_JS",
                                             "EM_CONFIG", "EM_CACHE", "NODE_PATH", "LD_LIBRARY_PATH")
           if key in os.environ}
    env.update(HOME=str(home), TZ="UTC", LC_ALL="C", SOURCE_DATE_EPOCH="1735689600",
               CC="emcc", CXX="em++", AR="emar", RANLIB="emranlib")
    version = subprocess.check_output(["emcc", "-v"], stderr=subprocess.STDOUT, env=env, text=True)
    llvm = re.search(r"clang version (\d+)\.", version)
    if not llvm or "wasm32-unknown-emscripten" not in version:
        raise ValueError("Expected an Emscripten Clang targeting wasm32")
    for key, tool in (("NM", "llvm-nm"), ("STRIP", "llvm-strip")):
        env[key] = tool + "-" + llvm[1] if shutil.which(tool + "-" + llvm[1]) else tool
    host = subprocess.check_output(["gcc", "-dumpmachine"], text=True).strip()
    steps = recipe(host, jobs)
    steps.append(survey_link(steps[-1]))
    if compact:
        steps.append(survey_link(steps[-2], 320))
    links = 4 if compact else 3
    header = {"upstream": pin, "configure_changes": edits, "compiler": version.splitlines()[:3],
              "recipe": steps, "builder_sha256": native.sha(Path(__file__))}
    print("Cross compiler", header["compiler"], flush=True)
    for args in steps[:-links]:
        native.run_logged(args, work, env, root / "build.log")
    directory = work / "texk/web2c"
    config = (directory / "w2c/c-auto.h").read_text()
    if "#define ZLIB_CONST 1" not in config:
        raise RuntimeError("Missed pinned zlib declaration")
    if "kpse_cv_kpse_debug=yes" not in (directory / "config.log").read_text(errors="replace").splitlines():
        raise RuntimeError("Kpathsea link probe failed")
    if not all("#define SIZEOF_" + key + " 4" in config for key in ("VOID_P", "INT", "LONG")):
        raise RuntimeError("Unexpected wasm32 C data model")
    header["compact"] = compact
    header["assets"] = link_modules(root, steps[-links:], env)
    (root / "wasm.json").write_text(json.dumps(header, indent=2) + "\n")
    print("Static Workers", header["assets"], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=native.ROOT / "out/wasm")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--compact", action="store_true", help="Also link a separate 320 MiB survey Worker")
    args = parser.parse_args()
    try:
        build(args.archive, args.output, args.jobs, compact=args.compact)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Cross build failed. {exc}")


if __name__ == "__main__":
    main()
