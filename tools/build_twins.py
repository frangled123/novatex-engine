#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build a pristine LuaHBTeX and an independently named, unpatched candidate."""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import struct
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
PIN = ROOT / "upstream.json"
CONFIGURE = ("--without-x", "--disable-shared", "--disable-all-pkgs", "--enable-luahbtex",
             "--disable-xetex", "--enable-missing", "-C", "CFLAGS=-O0", "CXXFLAGS=-O0")
LIBS = "zlib lua53 libpng zziplib graphite2 harfbuzz pplib"
OPTIMIZATIONS = {"O0": "-O0", "O2": "-O2", "O3": "-O3", "O3-lto": "-O3 -flto=2"}
PROGRAMS = {"reference": "luahbtex", "candidate": "novatex"}
CC, CXX = ("clang", "clang++") if sys.platform == "darwin" else ("gcc", "g++")
FORMAT_ARGS = ("--ini", "--progname=lualatex", "--jobname=lualatex", "--no-shell-escape",
               "--nosocket", "-recorder", "-interaction=nonstopmode", "-halt-on-error", "lualatex.ini")


def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def macho_diagnostics(image):
    """Locate signing and UUID differences without changing the executable or its checks."""
    if image[:4] != b"\xcf\xfa\xed\xfe":
        return {"layout": "other"}
    commands, size = struct.unpack_from("<II", image, 16)
    end = 32 + size
    data = bytearray(image)
    offset = 32
    hashes = {}
    sections = {}
    for _ in range(commands):
        kind, length = struct.unpack_from("<II", image, offset)
        if length < 8 or offset + length > end or end > len(image):
            raise ValueError("Invalid Mach-O command extent")
        if kind == 0x1B and length == 24:  # LC_UUID
            data[offset + 8:offset + length] = bytes(16)
        elif kind == 0x1D and length == 16:  # LC_CODE_SIGNATURE
            start, count = struct.unpack_from("<II", image, offset + 8)
            if start < end or start + count > len(image):
                raise ValueError("Invalid Mach-O signature extent")
            data[start:start + count] = bytes(count)
        elif kind == 0x19 and length >= 72:  # LC_SEGMENT_64
            start, count = struct.unpack_from("<QQ", image, offset + 40)
            nsects, = struct.unpack_from("<I", image, offset + 64)
            if 72 + nsects * 80 != length:
                raise ValueError("Invalid Mach-O section count")
            if count and start + count <= len(image):
                name = image[offset + 8:offset + 24].split(b"\0")[0].decode("ascii")
                hashes[name] = hashlib.sha256(image[start:start + count]).hexdigest()
                for pos in range(offset + 72, offset + length, 80):
                    section = image[pos:pos + 16].split(b"\0")[0].decode("ascii")
                    size, at = struct.unpack_from("<QI", image, pos + 40)
                    if not at:  # zero-fill sections have no bytes in the file
                        continue
                    if at < start or at + size > start + count:
                        raise ValueError("Invalid Mach-O section extent")
                    sections[name + "," + section] = hashlib.sha256(image[at:at + size]).hexdigest()
        offset += length
    if offset != end:
        raise ValueError("Invalid Mach-O command count")
    return {"layout": "Mach-O 64", "segments": hashes, "sections": sections,
            "excluding_uuid_signature": hashlib.sha256(data).hexdigest()}


def differences(left, right):
    return sorted(key for key in left.keys() | right.keys() if left.get(key) != right.get(key))


def compare_objects(root):
    """Distinguish compilation differences from changes introduced during linking."""
    def inventory(folder):
        return {p.relative_to(folder).as_posix(): sha(p) for p in folder.rglob("*.o") if p.is_file()}

    left = inventory(root / "reference")
    right = inventory(root / "candidate")
    changed = differences(left, right)
    return {"reference": len(left), "candidate": len(right), "different": len(changed),
            "first_differences": changed[:12]}


def apple_link_flags(root, env):
    """Probe the actual Xcode linker. Never suppress a linker diagnostic."""
    probe = root / "link-probe"
    flag = "-Wl,-reproducible"
    result = subprocess.run([CC, "-x", "c", "-", "-Wl,-fatal_warnings", flag, "-o", probe],
                            input="int main(void) { return 0; }\n", cwd=root, env=env,
                            capture_output=True, text=True, timeout=30)
    if result.returncode or result.stderr.strip() or not probe.is_file():
        print("Apple linker fallback to default flags", result.returncode, result.stderr[:500])
        return {}
    print("Apple linker accepted", flag)
    return {"LDFLAGS": flag}


def verify(archive, pin):
    if pin["patches"] != [] or pin["format"] != "lualatex" or pin["engine"] != "LuaHBTeX":
        raise ValueError("Twin baseline requires unmodified LuaHBTeX and lualatex")
    if sha(archive) != pin["archive_sha256"]:
        raise ValueError("Upstream archive SHA-256 mismatch")
    with gzip.open(archive, "rb") as stream:
        commit = subprocess.check_output(["git", "get-tar-commit-id"], input=stream.read(10240))
    if commit.decode().strip() != pin["commit"]:
        raise ValueError("Upstream archive Git commit mismatch")


def destination(path):
    output = path.resolve()
    if not output.is_relative_to(ROOT / "out") or output == ROOT / "out":
        raise ValueError("Use a new directory below out/")
    if any(c.isspace() for c in str(output)):
        raise ValueError("Use a build path without spaces for TeX Live makefiles")
    output.mkdir(parents=True, exist_ok=False)
    return output


def run_logged(args, cwd, env, log):
    print(cwd.name, shlex.join(args), flush=True)
    with log.open("ab") as stream:
        code = subprocess.call(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                               stdout=stream, stderr=subprocess.STDOUT)
    if code:
        raise RuntimeError(f"{args[0]} exited {code}, inspect {log}")


def recipe(jobs, optimization="O0"):
    flags = OPTIMIZATIONS[optimization]
    configure = [arg.replace("=-O0", "=" + flags) for arg in CONFIGURE]
    if optimization == "O3-lto":
        configure.append("LDFLAGS=-flto=2")
    make = ["make", f"-j{jobs}"]
    # Use upstream's recursive configure rules for just the dependencies of
    # this engine. Build the static libraries before parallel web2c compilation.
    return [
        ["../source/configure", *configure],
        ["make", "recurse", "CONF_SUBDIRS=texk/kpathsea"],
        ["make", "-C", "libs", "recurse", f"CONF_SUBDIRS={LIBS}"],
        ["make", "-C", "texk", "recurse", "CONF_SUBDIRS=web2c"],
        *([*make, "-C", f"libs/{lib}", "all"] for lib in LIBS.split()),
        [*make, "-C", "texk/web2c", "luahbtex"],
    ]


def compile_native(root, role, pin, jobs, env, optimization="O0"):
    directory = root / role
    directory.mkdir()
    for args in recipe(jobs, optimization):
        run_logged(args, directory, env, directory / "build.log")
    binary = root / "bin" / PROGRAMS[role]
    shutil.copy(directory / "texk/web2c/luahbtex", binary)
    version = subprocess.check_output([binary, "--version"], env=env, text=True).splitlines()[0]
    if f'LuaHBTeX, Version {pin["version"]} (' not in version:
        raise RuntimeError(f"Unexpected engine version {version}")
    return {"name": binary.name, "sha256": sha(binary), "version": version}


def runtime(root, create=True):
    # An independently located binary has a different SELFAUTOPARENT. Resolve
    # the active distribution's search roots before moving into the scratch tree.
    config = subprocess.check_output(["kpsewhich", "--all", "texmf.cnf"], text=True).splitlines()
    if not config or not all(Path(p).is_absolute() and Path(p).is_file() for p in config):
        raise ValueError("No absolute TeX Live configuration found")
    env = {"TEXMFCNF": os.pathsep.join(str(Path(p).parent) for p in config)}
    for key in ("TEXMFROOT", "TEXMFDIST", "TEXMFLOCAL", "TEXMFSYSVAR", "TEXMFSYSCONFIG"):
        env[key] = subprocess.check_output(["kpsewhich", "-var-value=" + key], text=True).strip()
    for directory in ("formats", "cache", "config", "home"):
        if create:
            (root / directory).mkdir()
        elif not (root / directory).is_dir():
            raise ValueError(f"Missing runtime directory {directory}")
    env.update(TEXFORMATS=str(root / "formats"), TEXMFVAR=str(root / "cache"),
               TEXMFCONFIG=str(root / "config"), TEXMFCACHE=str(root / "cache"),
               XDG_CACHE_HOME=str(root / "cache"), HOME=str(root / "home"))
    return env, [sha(Path(p)) for p in config]


def wrapper(root, role, settings, *, binary_root=None):
    # Quoted local paths stay in the ignored launcher. Execution goes directly
    # to the independently compiled binary, even with lualatex absent from PATH.
    script = root / "bin" / (role + "-lualatex")
    binary = (binary_root or root) / "bin" / PROGRAMS[role]
    lines = ["#!/bin/sh", "set -eu"]
    lines.extend(f"export {key}={shlex.quote(value)}" for key, value in sorted(settings.items()))
    command = shlex.join([str(binary), "--progname=lualatex", "--fmt=lualatex"])
    lines.append(f'exec {command} "$@"')
    script.write_text("\n".join(lines) + "\n", newline="\n")
    script.chmod(0o700)
    return script


def build(archive, output, jobs, optimization="O0"):
    if optimization != "O0" and sys.platform != "linux":
        raise ValueError("Optimization experiments currently require Linux GCC")
    pin = json.loads(PIN.read_text())
    verify(archive, pin)
    root = destination(output)
    settings, configs = runtime(root)
    (root / "source").mkdir()
    (root / "bin").mkdir()
    subprocess.run(["tar", "-xzf", archive.resolve(), "--strip-components=1", "--no-same-owner",
                    "-C", root / "source"], check=True)
    source = root / "source" / pin["directory"] / "luatex.c"
    if f'luatex_version_string = "{pin["version"]}"' not in source.read_text():
        raise ValueError("LuaHBTeX source version mismatch")
    # Do not inherit user compiler overrides or paths into the native builds.
    env = dict(PATH=os.environ["PATH"], HOME=settings["HOME"], TZ="UTC", LC_ALL="C",
               SOURCE_DATE_EPOCH="1735689600", CC=CC, CXX=CXX)
    if sys.platform == "darwin":
        env.update(apple_link_flags(root, env), ZERO_AR_DATE="1")
    tools = {}
    for name in (CC, CXX, "make", "kpsewhich", "git"):
        binary = shutil.which(name)
        if not binary:
            raise ValueError(f"Missing tool {name}")
        version = subprocess.check_output([binary, "--version"], text=True).splitlines()[0]
        tools[name] = {"version": version, "sha256": sha(Path(binary))}
    record = {"upstream": pin, "system": platform.system(), "arch": platform.machine(),
              "recipe": recipe(jobs, optimization), "format_args": FORMAT_ARGS, "toolchain": tools,
              "build_env": {k: v for k, v in env.items() if k not in {"PATH", "HOME"}},
              "texmf_cnf_sha256": configs, "binaries": {}, "builder_sha256": sha(Path(__file__))}
    if optimization != "O0":
        record["optimization"] = optimization
    for role in PROGRAMS:
        item = record["binaries"][role] = compile_native(root, role, pin, jobs, env, optimization)
        if role == "reference":
            # Generate the shared format once. Never reuse an installed .fmt
            # built by a possibly incompatible version of the system engine.
            texenv = dict(os.environ, **settings, TZ="UTC", SOURCE_DATE_EPOCH="1735689600",
                          FORCE_SOURCE_DATE="1")
            run_logged(["../bin/luahbtex", *FORMAT_ARGS], root / "formats", texenv,
                       root / "formats" / "init.log")
            record["format_sha256"] = sha(root / "formats/lualatex.fmt")
        item["launcher_sha256"] = sha(wrapper(root, role, settings))
    if sys.platform == "darwin":
        info = {role: macho_diagnostics((root / "bin" / name).read_bytes())
                for role, name in PROGRAMS.items()}
        record["mach_o_diagnostics"] = info
        record["object_comparison"] = compare_objects(root)
        print("Mach-O objects", json.dumps(record["object_comparison"]))
        for role in PROGRAMS:
            log = (root / role / "build.log").read_text(errors="replace")
            links = [line for line in log.splitlines() if " -o luahbtex " in line]
            print("Apple final link", role, "reproducible flag present",
                  bool(links and "-reproducible" in links[-1]))
        for key in ("segments", "sections"):
            print("Mach-O differences", key, differences(info["reference"].get(key, {}),
                                                         info["candidate"].get(key, {})))
        for role in PROGRAMS:
            print("Mach-O excluding UUID and signature", role, info[role].get("excluding_uuid_signature"))
    (root / "build.json").write_text(json.dumps(record, indent=2) + "\n")
    print("Built both engines in", root)
    print("Toolchain", record["arch"], tools[CC]["version"], tools[CXX]["version"])
    print("Shared format", record["format_sha256"])
    for role, item in record["binaries"].items():
        print(role, item["version"], item["sha256"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "out/twins")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--optimization", choices=OPTIMIZATIONS, default="O0",
                        help="Opt-in Linux GCC experiments. Use O0 for release checks.")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    try:
        build(args.archive, args.output, args.jobs, args.optimization)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Build failed. {exc}")


if __name__ == "__main__":
    main()
