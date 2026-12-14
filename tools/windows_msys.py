# SPDX-License-Identifier: GPL-2.0-or-later
"""Use MSYS2 in a disposable Windows runner. No Action or persistent cache."""

import html
import os
from pathlib import Path
import re
import subprocess
import sys

if __package__:
    from . import build_twins as native, check_platform, setup_portable
else:
    import build_twins as native
    import check_platform
    import setup_portable

BASE = "https://repo.msys2.org/distrib/x86_64/"
PACKAGE = "mingw-w64-clang-aarch64-texlive-bin"
ARM_DIR = "clangarm64"


def evidence(root):
    for page, url in (("arm", "https://www.msys2.org/docs/arm64/"),
                      ("package", "https://packages.msys2.org/packages/" + PACKAGE)):
        dest = root / (page + ".html")
        try:
            setup_portable.fetch(url, dest)
        except subprocess.CalledProcessError:
            print("MSYS2 documentation unavailable", url, flush=True)
            continue
        print("MSYS2 documentation", url, native.sha(dest))
        lines = html.unescape(re.sub("<[^>]+>", " ", dest.read_text(encoding="utf-8")))
        for line in lines.splitlines():
            if re.search(r"CLANGARM64|emulat|aarch64|luahbtex\.exe|lualatex\.exe|2026\.", line, re.I):
                print("MSYS2 reference", " ".join(line.split())[:300])


def base_name(index):
    # Bash and pacman can be emulated. The CLANGARM64 programs cannot.
    names = re.findall(r'href="(msys2-base-x86_64-[0-9]{8}\.sfx\.exe)"', index)
    if not names:
        raise RuntimeError("Missing dated MSYS2 base")
    return max(names)


def install_base(root):
    msys = Path("C:/msys64")
    if (msys / "usr/bin/bash.exe").is_file() and (msys / "usr/bin/pacman.exe").is_file():
        return msys
    dest = Path(os.environ["RUNNER_TEMP"]) / "novatex-msys"
    if (dest / "msys64/usr/bin/pacman.exe").is_file():
        return dest / "msys64"
    index = root / "base.html"
    setup_portable.fetch(BASE, index)
    name = base_name(index.read_text())
    digest = root / "base.sha256"
    setup_portable.fetch(BASE + name + ".sha256", digest)
    archive = root / name
    setup_portable.fetch(BASE + name, archive)
    expected = digest.read_text().split()[0]
    if native.sha(archive) != expected:
        raise RuntimeError("MSYS2 base digest mismatch")
    print("MSYS2 base", name, expected, flush=True)
    # A fresh runner-local tree, never added to the workflow PATH.
    dest.mkdir()
    subprocess.run([archive, "-y", "-o" + str(dest)], cwd=root, check=True, timeout=180)
    return dest / "msys64"


def shell(msys, system):
    bash = msys / "usr/bin/bash.exe"
    print("MSYS2 shell", system, check_platform.pe_arch(bash), native.sha(bash), flush=True)
    return bash, dict(os.environ, MSYSTEM=system, CHERE_INVOKING="1", MSYS2_PATH_TYPE="minimal")


def prepare(root, packages):
    if sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true":
        raise RuntimeError("Requires an ephemeral Windows runner")
    msys = install_base(root)
    bash, env = shell(msys, "CLANGARM64")
    subprocess.run([bash, "-lc", "set -e; echo \"$MSYSTEM $MINGW_PREFIX\"; pacman-conf --repo-list; "
                    "test \"$MINGW_PREFIX\" = /clangarm64"], cwd=root, env=env, check=True, timeout=240)
    config = msys / "etc/pacman.conf"
    content = config.read_text()
    if "[clangarm64]" not in content.splitlines():
        # x64 bases may ship this repository disabled. Use the vendor mirror list
        # and normal signature verification, leaving the base installation alone.
        if not (msys / "etc/pacman.d/mirrorlist.mingw").is_file():
            raise RuntimeError("Missing MSYS2 mirror list")
        content += "\n[clangarm64]\nInclude = /etc/pacman.d/mirrorlist.mingw\n"
    (root / "pacman.conf").write_text(content, newline="\n")
    command = ("set -e; pacman --config ./pacman.conf -Sy --needed --noconfirm " +
               " ".join(packages) + "; pacman -Q " + " ".join(packages))
    subprocess.run([bash, "-lc", command], cwd=root, env=env, check=True, timeout=900)
    return msys


def isolate(root, binary_dir):
    # Resolve installed macro/config paths before narrowing the child's PATH.
    settings, configs = native.runtime(root)
    system = Path(os.environ["SystemRoot"])
    settings["PATH"] = os.pathsep.join(str(p) for p in (binary_dir, system / "System32", system))
    settings.update(MKTEXFMT="0", TEXMFHOME=str(root / "home"))
    return {k: v.replace("\\", "/") for k, v in settings.items()}, configs
