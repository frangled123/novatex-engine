#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compare changed math loading on a disposable copy, never rewrite a fixture."""

import argparse
import os
from pathlib import Path
import sys
import tarfile
import tempfile

if __package__:
    from . import check_startup, review_tenkana as review
else:
    import check_startup
    import review_tenkana as review

bp, bench, require = review.bp, review.bench, review.require
ARCHIVE = "c46f1549fef975c82576285118333bfcbf9f66d746a21889ddf23be465bc42d7"
SYMBOLS = "∇𝛁∂∮∫河"
OVERLAY = {
    "lua-uni-algos": "a7f9a14f2cb5dedd3d67997d9db3de9cfdef7003a797b33892fa8728578dfb95",
    "unicode-data": "7d5f6b792998a88341751fc7641a17a78f84aa393130586fb51a852c627b58f7",
    "latex": "1ae770eab0866a96186fe4156b7f5d61c17c784be40efd8d971508f5afc08d15",
    "l3kernel": "90c76c88968d5ad33c71404e9f3f449806c3352e74327900b6e22bef1df70a49",
    "firstaid": "1ccb418d173027a13e4a07e0c623939a03846b09fc4b0bf7c2c11f9e8474ca63",
    "fontspec": "78fa48bd8417ff609e30a5d2e473177903f4e7604c353dd559dacb0c8d6de25d",
    "unicode-math": "b942cda7caec4a597f839890af02553aaad319a873579a41e19344a95747633d",
    "amsmath": "26ef2fb3ffd9e21cccda1e59f35afe8fb1cdf0c4259c04f3c8dad2400792634b",
    "tools": "9c2b38f957eeb55275592700faffeb34b9e6f9e120b5874da5fde262e9fb531c",
    "graphics": "062da36ab417feedb4e10ceb84144694eccd107cfb50a08dc5150da81f5b2373",
}


def variants():
    mixed = check_startup.MIXED
    command = br"\setmathfont{XITSMath-Regular.otf}"
    yield "reference", mixed
    yield "name", check_startup.changed(mixed, [(command, br"\setmathfont{XITS Math}")])
    yield "harfbuzz", check_startup.changed(mixed, [
        (command, br"\setmathfont[Renderer=HarfBuzz]{XITSMath-Regular.otf}")])
    yield "lum", check_startup.changed(mixed, [(b"amsmath,unicode-math", b"amsmath,lum-xits"),
                                               (command, b"")])


def support(archive):
    require(review.sha(archive) == ARCHIVE, "Expected the unmodified TL revision 80357")
    result = {}
    with tarfile.open(archive, "r:xz") as tar:
        for file in tar:
            path = Path(file.name)
            if path.parent.as_posix() == "tex/lualatex/lua-unicode-math" and file.isreg():
                require(path.suffix in (".sty", ".lua", ".fd") and path.name not in result, "Unexpected package")
                result[path.name] = tar.extractfile(file).read()
    return result


def new_format(archives, work, binary, env):
    """Separate compatibility check for the newer NFSS API. Never replace the pinned format."""
    tree = work / "overlay"
    tree.mkdir()
    for name, expected in OVERLAY.items():
        archive = archives / (name+".tar.xz")
        require(review.sha(archive) == expected, f"Different release of {name}")
        with tarfile.open(archive, "r:xz") as tar:
            for entry in tar:
                if entry.isreg() and entry.name.startswith("tex/"):
                    with (tree / Path(entry.name).name).open("xb") as f:
                        f.write(tar.extractfile(entry).read())
    env.update(TEXFORMATS=str(work), TEXINPUTS=f".:{tree}:", LUAINPUTS=f".:{tree}:")
    command = [binary, *bp.native.FORMAT_ARGS]
    bench.run(command, work)
    return review.sha(work / "lualatex.fmt")


def measure(folder, tool, mode, files, fmt, rows):
    bp.st.stage(folder, files)
    row = rows[mode] = {"source": bench.sha(files["main.tex"])}
    try:
        result, pdf = bp.ed.original(tool, folder, files)
    except RuntimeError as exc:
        if mode == "reference" or not (folder / "main.log").exists():
            raise
        row.update(status="failed", error=str(exc))
        # Keep the rejection. A PDF left on a failed diagnostic is useful for
        # glyph analysis but cannot count as a converged output or timing.
        pdf = folder / "main.pdf"
        if not pdf.exists() or not str(exc).startswith("Unexpected diagnostic:"):
            return
        log = (folder / "main.log").read_text(errors="replace")
        row.update(status="rejected", warnings=[s for s in log.splitlines() if "Warning:" in s],
                   generated={p.name: review.sha(p) for p in folder.glob("main.*")
                              if p.suffix not in (".tex", ".fls", ".log", ".pdf")})
    else:
        row.update(status="built", ms=result["ms"], passes=result["passes"], warnings=result["warnings"],
                   generated=result["generated"])
    evidence = []
    proof = bench.fingerprint(pdf, 120, evidence=evidence, include_words=True)
    if mode == "reference":
        check_startup.glyphs(evidence, mixed=True)
    glyphs = [g for page in evidence for g in page["glyphs"]]
    row.update(resources=review.resources(folder, fmt),
               proof=proof, glyphs=review.digest(glyphs),
               symbols={s: sorted({(g["font"], g["gid"], g["code"]) for g in glyphs if g["char"] == s})
                        for s in SYMBOLS})
    reference = rows["reference"]
    diff = bench.differences(reference["proof"], proof)
    row["differences"] = diff + [k for k in ("glyphs", "symbols", "warnings", "generated")
                                 if row[k] != reference[k]]
    row["bytes"] = review.layout.byte_difference((folder.parent / "reference/main.pdf").read_bytes(),
                                                 pdf.read_bytes())
    if mode != "reference" and row["differences"] and row["status"] == "built":
        row["status"] = "different"


def run(args):
    require(sys.platform == "linux" and os.getuid() != 0, "Use an unprivileged Linux user")
    twins = args.twins.resolve()
    _, baseline = check_startup.check_twins.verify_install(twins)
    settings, configs = bp.native.runtime(twins, create=False)
    require(baseline["optimization"] == "O2" and configs == baseline["texmf_cnf_sha256"],
            "Expected the O2 reference and its TeX configuration")
    package = support(args.archive)
    report = dict(archive=ARCHIVE, reference=review.sha(twins / "bin/luahbtex"),
                  fmt=baseline["format_sha256"], rows={})
    root = bp.native.destination(args.output)
    saved = bench.ENV.copy()
    try:
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            work = Path(tmp)
            env = review.local_env(work, settings)
            bench.ENV.clear()
            bench.ENV.update(env)
            tool = work / "lualatex"
            tool.symlink_to(twins / "bin/luahbtex")
            if args.overlay:
                report["overlay"] = OVERLAY
                report["fmt"] = new_format(args.overlay, work, twins / "bin/luahbtex", bench.ENV)
            for mode, source in variants():
                files = {**(package if mode == "lum" else {}), "main.tex": source}
                measure(work / mode, str(tool), mode, files, report["fmt"], report["rows"])
                row = report["rows"][mode]
                print(mode, row["status"], row.get("differences", row.get("error")))
    finally:
        bench.ENV.clear()
        bench.ENV.update(saved)
        bench.save_report(report, root / "math.json")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("twins", "archive", "output"):
        cli.add_argument("--"+name, type=Path, required=True)
    cli.add_argument("--overlay", type=Path, help="directory of pinned TeX Live archives for a second format")
    run(cli.parse_args())
