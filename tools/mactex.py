# SPDX-License-Identifier: GPL-2.0-or-later
"""Restrict MacTeX resources to a system distribution and two recorded public exceptions."""

from pathlib import Path
import re
import subprocess


PUBLIC = {
    "pdftexconfig.tex": "texmf-config/tex/generic/tex-ini-files/pdftexconfig.tex",
    "language.dat": "texmf-var/tex/generic/config/language.dat",
}


def lookup(option):
    result = subprocess.check_output(["kpsewhich", option], text=True, timeout=15).splitlines()
    if len(result) != 1 or not Path(result[0]).is_absolute() or ".." in Path(result[0]).parts:
        raise ValueError("Missing or ambiguous MacTeX location")
    return Path(result[0])


def installation():
    root = lookup("-var-value=TEXMFROOT")
    if not re.fullmatch(r"/usr/local/texlive/20[0-9]{2}", root.as_posix()) or root.resolve(strict=True) != root:
        raise ValueError("Expected a versioned system MacTeX installation")
    for key, sub in (("TEXMFDIST", "texmf-dist"), ("TEXMFSYSCONFIG", "texmf-config"),
                     ("TEXMFSYSVAR", "texmf-var")):
        path = lookup("-var-value=" + key)
        if path != root / sub or path.resolve(strict=True) != path:
            raise ValueError(f"Unexpected MacTeX {key}")
    return root


def allowed(path, root):
    """Inspect the recorder-selected file only. Do not scan for basename matches."""
    if ".." in path.parts:
        return False
    if path.name in PUBLIC:
        if path != root / PUBLIC[path.name] or lookup(path.name) != path:
            raise ValueError(f"Wrong recorded MacTeX file {path.name}")
    elif not path.is_relative_to(root / "texmf-dist"):
        return False
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError("Changed MacTeX resource path")
    return True


def font(name, root):
    path = lookup(name)
    if path.name != name or not allowed(path, root):
        raise ValueError("Font outside MacTeX distribution")
    return path
