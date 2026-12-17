#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Local installed-CLI faults on a disposable article with no native session."""

import argparse
import os
from pathlib import Path
import subprocess

if __package__:
    from . import bench_prefix as bp
else:
    import bench_prefix as bp

st, require, sha = bp.st, bp.require, bp.native.sha


def paper(value, indent=1):
    files = st.project(value)
    return bp.change(files, "main.tex", r"\begin", fr"\setlength{{\parindent}}{{{indent}em}}\begin")


def swap(path, data):
    stamp = path.stat()
    require(stamp.st_size == len(data), "Not an equal-length edit")
    other = path.with_suffix(".replacement")
    other.write_bytes(data)
    os.utime(other, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    os.replace(other, path)
    require(path.stat().st_mtime_ns == stamp.st_mtime_ns, "Timestamp changed")


def run(base):
    src, dest = base / "source notes", base / "output"
    entry, cancel = src / "main.tex", base / "cancel"
    earlier = base / "texmf/tex/latex"
    earlier.mkdir(parents=True)
    shadow = earlier / "article.cls"
    bp.bench.ENV["TEXMFHOME"] = str(base / "texmf")
    original = Path(subprocess.check_output(["kpsewhich", "article.cls"], env=bp.bench.ENV, text=True).strip())
    st.stage(src, paper(20))
    prefix = base / "install"
    bp.daily.package_preview.manage("install", prefix)
    program = prefix / bp.daily.package_preview.PROGRAM
    first, final = bp.daily.invoke(program, src, dest, ["--full"])
    target = dest / ".novatex/preview.pdf"
    seq, folder = 0, None
    switches = ["--layout-aux", "--overlap-checks", "--cancel-file", cancel]
    with st.editor(program, entry, dest, switches=switches) as send:
        def verify(files, expected, reason=None):
            nonlocal seq, folder
            seq += 1
            st.stage(src, files)
            row = send(seq)
            print(seq, row.get("layout_aux"), row.get("reason"), row.get("evidence_issue"),
                  len(row.get("calls", [])), flush=True)
            require(row["status"] == "unverified" and row["layout_aux"] == expected and
                    (not reason or row["reason"] == reason), row.get("error", "Unexpected recovery"))
            require(len(row["calls"]) == (1 if expected == "seeded" else 2), "Unexpected pass count")
            aux, = (dest / ".novatex").rglob("main.aux")
            require(not folder or (aux.parent != folder and not folder.exists()), "Reused private directory")
            folder = aux.parent
            clean = base / ("clean-" + str(seq))
            st.stage(clean, files)
            _, pdf = bp.ed.original(bp.bench.executable("lualatex"), clean, files)
            proof, ref = bp.daily.check_pdf(target), bp.daily.check_pdf(pdf)
            require(not bp.bench.differences(ref, proof) and ref["glyphs"] == proof["glyphs"]
                    and aux.read_bytes() == pdf.with_suffix(".aux").read_bytes(), "Clean build disagrees")
            require(sha(final) == first["sha256"] and sha(target) == row["sha256"]
                    and all((src / p).read_bytes() == data for p, data in files.items()), "Changed publication")
            return proof

        before = verify(paper(20), "cold")
        swap(src / "notes/c.tex", paper(21)["notes/c.tex"])
        require(before["glyphs"] != verify(paper(21), "seeded")["glyphs"], "Lost equal-length edit")
        require(before["glyphs"] == verify(paper(20), "seeded")["glyphs"], "Undo did not restore the draft")
        verify(paper(20, 2), "seeded")
        verify(paper(21), "cold", "mixed-layout-edit")
        (folder / "main.aux").write_bytes(br"\input{must-never-run}")
        verify(paper(20), "cold", "private-state-changed")
        shadow.write_bytes(original.read_bytes() + b"\n% A\n")
        verify(paper(20), "cold", "lookup-or-resource-changed")
        swap(shadow, original.read_bytes() + b"\n% B\n")
        verify(paper(20), "cold", "lookup-or-resource-changed")
        shadow.unlink()
        verify(paper(20), "cold", "lookup-or-resource-changed")
        good = sha(target)
        cancel.touch()
        seq += 1
        require("cancelled" in send(seq)["error"] and sha(target) == good, "Cancelled preview published")
        cancel.unlink()
        (src / "notes/c.tex").write_bytes(b"\\InvalidMeasure\n")
        seq += 1
        require("c.tex:1:" in send(seq)["error"] and sha(target) == good and sha(final) == first["sha256"],
                "Error location or previous PDF lost")
        verify(paper(20), "cold")
        verify(paper(21), "seeded")
    require(not folder.exists() and not (dest / ".busy").exists(), "Leaked session")
    print("Verified layout, replacement, undo, mixed edit, unsafe aux, shadow, cancellation and error")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, required=True)
    run(bp.native.destination(cli.parse_args().output))
