#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Provision a disposable public CI workspace on macOS or Windows."""

import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "out" / "dependencies"
WINDOWS = sys.platform == "win32"
MIRRORS = ("https://ctan.math.illinois.edu/systems/texlive/tlnet",
           "https://mirrors.rit.edu/CTAN/systems/texlive/tlnet")
PACKAGES = ("collection-luatex", "collection-latexrecommended", "ctex", "luatexja", "zhnumber",
            "xits", "pgf", "unicode-math", "hyperref", "tex-gyre", "lm", "lm-math")

# TeX Live retired fandol. Preserve the exact fonts used by the existing
# CJK and engine checks without installing anything outside this TeX tree.
FANDOL = {
    "FandolSong-Regular.otf": "a3820003227d4abe31fe28b493200d94a849ccfd078b50a019264f70353020b0",
    "FandolSong-Bold.otf": "ffa76a70e128947a4dd22151d5ee829b23e24ce3cb6fe8ad49891cd1c2d9e9b9",
    "FandolHei-Regular.otf": "4afa97aa8751e0118617df88272b58d43691b5cffb7ea024c4580496e9f34d28",
    "FandolHei-Bold.otf": "42ca2de27b45e16a284768673b6205a5add9e17871ee0e7db9c0d03f061d96fd",
    "FandolKai-Regular.otf": "ea7e7fb4f9b3ac694a68d43946e04d21deed6e8c29a7c2d3081e1a4138f2f827",
    "FandolFang-Regular.otf": "d838ad32ce2244d8144f408c37fe71065aba6fbbc80759a4d2aa2033948d5bc9",
    "README": "8932d78a54ec4da6a3ff6e85c132f923bd8d6a7066f1e0eb3b3d8dae29bfb75c",
    "COPYING": "853b586f0d520493390e571431afaf36a5fbb27dcfd239338a7ee9b0505cb004",
}


def install_fandol(tex, archive):
    # Check members, not ZIP timestamps. Never extract paths from the archive.
    payload = {}
    with zipfile.ZipFile(archive) as package:
        for name, expected in FANDOL.items():
            key = "fandol/" + name
            if package.namelist().count(key) != 1 or package.getinfo(key).file_size > 8 << 20:
                raise ValueError("Missing, duplicate or oversized member " + name)
            content = package.read(key)
            if hashlib.sha256(content).hexdigest() != expected:
                raise ValueError("Fandol checksum mismatch for " + name)
            payload[name] = content
    for name, content in payload.items():
        group = "fonts/opentype/public" if name.endswith(".otf") else "doc/fonts"
        directory = tex / "texmf-local" / group / "fandol"
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / name).open("xb") as stream:
            stream.write(content)


def fetch(url, target):
    subprocess.run(["curl", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
                    "--retry", "2", "--max-time", "120", "-o", target, url], check=True)


def provision_fandol(tex, selected):
    archive = DEST / "fandol.zip"
    for mirror in dict.fromkeys((selected, *MIRRORS)):
        base = mirror.removesuffix("/systems/texlive/tlnet")
        try:
            fetch(base + "/obsolete/fonts/fandol.zip", archive)
        except subprocess.CalledProcessError:
            continue
        # Never retry a content or integrity failure as a transport issue.
        install_fandol(tex, archive)
        return
    raise RuntimeError("No reachable Fandol archive")


def download_installer():
    name = "install-tl.zip" if WINDOWS else "install-tl-unx.tar.gz"
    installer = DEST / name
    checksum = DEST / (name + ".sha512")
    for mirror in MIRRORS:
        try:
            fetch(mirror + "/" + name + ".sha512", checksum)
            fetch(mirror + "/" + name, installer)
        except subprocess.CalledProcessError:
            continue
        digest = hashlib.sha512(installer.read_bytes()).hexdigest()
        if digest not in checksum.read_text().split():
            raise RuntimeError("TeX Live installer checksum mismatch")
        print("TeX Live installer", mirror, name, digest, flush=True)
        return installer, mirror
    raise RuntimeError("No verified TeX Live installer")


def install_profile(tex, arch):
    # Setting only TEXDIR leaves the format/config trees at system defaults.
    directories = {"TEXDIR": tex, "TEXMFLOCAL": tex / "texmf-local",
                   "TEXMFSYSCONFIG": tex / "texmf-config", "TEXMFSYSVAR": tex / "texmf-var",
                   "TEXMFHOME": tex / "user/texmf", "TEXMFCONFIG": tex / "user/texmf-config",
                   "TEXMFVAR": tex / "user/texmf-var"}
    return "\n".join(["selected_scheme scheme-basic",
                      *(f"{key} {value.as_posix()}" for key, value in directories.items()),
                      f"binary_{arch} 1", "instopt_portable 1", "instopt_adjustpath 0",
                      "tlpdbopt_install_docfiles 0", "tlpdbopt_install_srcfiles 0",
                      "tlpdbopt_create_formats 0", "tlpdbopt_desktop_integration 0",
                      "tlpdbopt_file_assocs 0", "tlpdbopt_w32_multi_user 0", ""])


def install_tex():
    installer, mirror = download_installer()
    unpack = DEST / "installer"
    unpack.mkdir()
    subprocess.run(["tar", "-xf", installer, "-C", unpack], check=True)
    script, = unpack.glob("install-tl-*/install-tl")
    embedded = script.parent / "tlpkg/tlperl/bin/perl.exe"
    perl = embedded if embedded.is_file() else shutil.which("perl")
    if not perl:
        raise RuntimeError("No Perl for TeX Live")
    tex = DEST / "texlive"
    profile = DEST / "portable.profile"
    arch = "windows" if WINDOWS else "universal-darwin"
    profile.write_text(install_profile(tex, arch), newline="\n")
    subprocess.run([perl, script, "-no-gui", "-repository", mirror, "-profile", profile],
                   cwd=script.parent, check=True, timeout=900)
    binary = tex / "bin" / arch
    os.environ["PATH"] = str(binary) + os.pathsep + os.environ["PATH"]
    tlmgr = binary / ("tlmgr.bat" if WINDOWS else "tlmgr")
    subprocess.run([tlmgr, "--repository", mirror, "install", *PACKAGES], check=True, timeout=900)
    provision_fandol(tex, mirror)
    subprocess.run(["mktexlsr"], check=True)
    for name, digest in FANDOL.items():
        if name.endswith(".otf"):
            found = Path(subprocess.check_output(["kpsewhich", name], text=True).strip())
            if hashlib.sha256(found.read_bytes()).hexdigest() != digest:
                raise RuntimeError("Unexpected Fandol identity for " + name)
    subprocess.run(["fmtutil-sys", "--byfmt", "lualatex"], check=True)
    return binary


def conda_poppler(target):
    # Use only the public conda-forge channel. No defaults, profiles or account.
    paths = {"osx-64": "bin/micromamba", "win-64": "Library/bin/micromamba.exe"}
    member = paths[target]
    prefix = DEST / "poppler"
    meta = DEST / "micromamba.json"
    fetch("https://api.anaconda.org/release/conda-forge/micromamba/2.3.2", meta)
    packages = [row for row in json.loads(meta.read_text())["distributions"]
                if row["basename"].startswith(target + "/") and row["basename"].endswith(".tar.bz2")]
    row = max(packages, key=lambda p: p["attrs"]["build_number"])
    archive = DEST / "micromamba.tar.bz2"
    fetch("https://conda.anaconda.org/conda-forge/" + row["basename"], archive)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != row["sha256"]:
        raise RuntimeError("micromamba checksum mismatch")
    print("Public conda-forge bootstrap", row["basename"], digest, flush=True)
    binary = DEST / Path(member).name
    with tarfile.open(archive) as source, binary.open("xb") as out:
        with source.extractfile(member) as handle:
            shutil.copyfileobj(handle, out)
    binary.chmod(0o700)
    subprocess.run([binary, "create", "--no-rc", "--override-channels", "-c", "conda-forge",
                    "--platform", target, "-y", "-p", prefix, "poppler"],
                   env=dict(os.environ, MAMBA_ROOT_PREFIX=str(DEST / "mamba")), check=True, timeout=480)
    return prefix / Path(member).parent


def main():
    if sys.platform not in {"win32", "darwin"} or os.environ.get("GITHUB_ACTIONS") != "true":
        sys.exit("Only for disposable GitHub Windows and macOS jobs")
    DEST.mkdir(parents=True)
    print(platform.platform(), platform.machine(), sys.version, flush=True)
    if WINDOWS:
        poppler = conda_poppler("win-64")
    elif platform.machine() == "x86_64":
        # Intel Homebrew no longer has bottles for all Poppler dependencies.
        poppler = conda_poppler("osx-64")
    else:
        subprocess.run(["brew", "install", "poppler"], check=True, timeout=650,
                       env=dict(os.environ, HOMEBREW_NO_ANALYTICS="1", HOMEBREW_NO_AUTO_UPDATE="1"))
        poppler = Path(subprocess.check_output(["brew", "--prefix", "poppler"], text=True).strip()) / "bin"
    tex = install_tex()
    with Path(os.environ["GITHUB_PATH"]).open("a", encoding="utf-8") as handle:
        print(poppler, file=handle)
        print(tex, file=handle)


if __name__ == "__main__":
    main()
