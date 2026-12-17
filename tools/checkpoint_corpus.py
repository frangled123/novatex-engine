# SPDX-License-Identifier: GPL-2.0-or-later
"""Freeze additional external trajectories before running the new engine."""
from hashlib import sha256
from pathlib import Path

# TeX Live documentation, LPPL 1.3c (see the corresponding package README).
# Keep failures in the denominator. No third-party source is bundled.
FROZEN = (
    ("tianqing", "pgfornament-han/samples/tianqing-beamer-sample.tex",
     "d580e3a74c19d823b141ae1bfc78140d0b80df6a47963d8e26a9513ee42b3999",
     "有一件很美好的事情", "还有一件美好的事情"),
    ("leading", "zhlineskip/zhlineskip-test.tex",
     "54d25ff4e504da5dca8116d9640ad4b23d106675cebe1e38448d17a28803cf49",
     r"\zhlipsum[5]", r"\zhlipsum[6]"),
    ("metadata", "newpax/doc-input2.tex",
     "7b4757ff80820743e3a6251ab12fef0d5b2a57838cbe3543084b15c9ed34495c",
     "blub", "New terminal note"),
)


def frozen(docs):
    for key, name, digest, old, new in FROZEN:
        path = Path(docs)/"latex"/name
        data = path.read_bytes()
        if sha256(data).hexdigest() != digest or data.count(old.encode()) != 1:
            raise ValueError("Changed holdout "+key)
        original = {path.name: data}
        edit = {path.name: data.replace(old.encode(), new.encode())}
        yield key, "frozen", path.name, [("first", original), ("edit", edit),
                                         ("undo", original), ("redo", edit)]


def notebook():
    """Distinct physical chapters. Keep the old loop-based control unchanged."""
    opening = br"""\documentclass[oneside,openany]{book}
\usepackage{amsmath,hyperref}
\newcommand{\gauge}[2]{\par Station #1. The two marks gave \(h_{#2}=(a+b)/2\).
The observer crossed the footbridge and checked the reading against the tide table.}
\begin{document}
\tableofcontents
"""
    chapters = []
    for chapter in range(1, 25):
        body = [rf"\chapter{{Crossing {chapter}}}\label{{ch:{chapter}}}",
                rf"Morning observation {chapter}. Final report on page~\pageref{{ch:24}}."]
        body.extend(rf"\gauge{{{chapter}}}{{{j}}}" for j in range(1, 11))
        chapters.append("\n".join(body).encode()+b"\n")
    data = opening + b"".join(chapters) + b"\\end{document}\n"
    base = {"logbook.tex": data}
    versions = [("first", base)]
    for label, n in (("tail", 24), ("middle", 12), ("body", 1)):
        old = f"Morning observation {n}.".encode()
        assert data.count(old) == 1
        versions.append((label, {"logbook.tex": data.replace(old, b"Evening measurement.")}))
    return "logbook", "control", "logbook.tex", versions + [("undo", base), ("redo", versions[1][1])]
