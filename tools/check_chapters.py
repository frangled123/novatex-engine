#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise dynamic chapter admission, retirement and publication on isolated copies."""

import argparse
from pathlib import Path
import struct
import zlib

if __package__:
    from . import chapter_replay as chapters, check_isolation as isolation
else:
    import chapter_replay as chapters
    import check_isolation as isolation

bench, native, session = chapters.bench, chapters.native, chapters.session
require = chapters.require


def article(parts, *, math=False):
    index = b"\\newpage\n".join(b"\\input{" + n.encode() + b"}\n" for n in parts)
    packages = b"\\usepackage{amsmath}\n" if math else b""
    return {"main.tex": chapters.MAIN + packages + chapters.START, "body.tex": index, **parts}


def notebook():
    return article({"inlet.tex": b"Morning. Two red pennants marked the ferry.\n",
                    "ridge-2.tex": b"At noon the wind swung north.\n",
                    "grove.tex": b"At dusk three lanterns lit the path.\n"})


def warm_fonts(paths, out, report):
    # Compare *all* subsequent .fls reads, including Lua cache hits. A first
    # use of Sans can read the original OTF, then every other role reads .luc.
    files = article({"fonts.tex": br"\section{Heading} Roman. \sffamily Sans sample."})
    row = report["font_warmup"] = {}
    folder = chapters.full(paths, out / "fonts", files, row)
    chapters.sample(folder, files, row, report, [])
    require(any("Sans" in font for p in row["pages"] for font in p["fonts"]), "Missing sans control")


def square(gray):
    """Original one-pixel grayscale patch for a real external graphic lookup."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes([0, gray]))) + chunk(b"IEND", b""))


def revisions(seed, extended):
    for label, name, text in (("first", "inlet.tex", b"A white pennant replaced both red flags."),
                              ("middle", "ridge-2.tex", b"The wind stopped.\n\nThe reeds stood still."),
                              ("last", "grove.tex", b"By dusk the path was dark.")):
        yield label, {**seed, name: text + b"\n"}
    yield "undo", dict(seed)
    yield "new-file", {**seed, "extra.tex": b"An extra dependency.\n"}
    if not extended:
        return
    yield "order", article(dict(reversed([(k, v) for k, v in seed.items() if k not in ("body.tex", "main.tex")])))
    for kind in ("font", "time", "random", "callback"):
        yield kind, {**seed, "grove.tex": seed["grove.tex"] + isolation.CONTROLS[kind] + b"\n"}
    for kind, content in (
            ("macro", br"\newcommand{\wind}{South}\wind{} breeze."),
            ("figure", br"\begin{center}\rule{28mm}{4mm}\end{center}"),
            ("optional", br"\IfFileExists{extra.tex}{\input{extra.tex}}{No extra.}")):
        files = {**seed, "ridge-2.tex": content + b"\n"}
        yield kind, files
    yield "present", {**files, "extra.tex": b"Extra sheet arrived.\n"}
    main = seed["main.tex"].replace(br"\begin{document}", b"\\usepackage{ifthen}\n\\begin{document}")
    package = {**seed, "main.tex": main, "grove.tex": br"\ifdefined\wind Local.\else Installed.\fi"}
    yield "installed-package", package
    yield "shadow", {**package, "ifthen.sty": b"\\ProvidesPackage{ifthen}\n\\def\\wind{South}\n"}
    for label, value in (("image", 32), ("repaint", 192)):
        yield label, {**seed, "main.tex": chapters.MAIN + b"\\usepackage{graphicx}\n" + chapters.START,
                      "ridge-2.tex": br"A patch \includegraphics[width=8mm]{mark.png}.",
                      "mark.png": square(value)}
    toc = {**seed, "inlet.tex": b"\\tableofcontents\n\\section{Flag code}\n" + seed["inlet.tex"]}
    yield "contents", toc
    yield "lua-write", {**toc, "grove.tex": br"""\directlua{local f=assert(io.open("main.events","w"))
f:write("Lanterns out") f:close()}The record is closed."""}


def verify_controls(report, extended):
    rows = report["edits"]
    original = report["seed"]["builds"]["clean"]["pages"]
    for i, entry in enumerate(rows):
        row = entry["builds"]["session"]
        if i < 4:
            require(row["decision"] == "hit" and len(row["pages"]) == 3, "Expected live chapter hit")
            changed = [n for n, (a, b) in enumerate(zip(original, row["pages"])) if a != b]
            require(changed == ([i] if i < 3 else []), f"Unexpected chapter change {changed}")
        else:
            require(row["decision"] == "fallback" and row["reason"], "Unverified replay")
        print("Chapter control", entry["step"], row["decision"], row.get("reason", ""), flush=True)
    if extended:
        by_name = {e["step"]: e["builds"]["session"] for e in rows}
        require(by_name["lua-write"]["events"] == "Lanterns out", "Missing Lua output")
        require(".toc" in by_name["contents"]["aux"], "Contents missing")
        for a, b in (("optional", "present"), ("installed-package", "shadow"), ("image", "repaint")):
            require(by_name[a]["pages"] != by_name[b]["pages"], "Lookup changed without effect")


def direct_input(engine, folder, sources, row):
    """Same command-line input convention as the gate, no hook or preloaded aux."""
    start = chapters.CLOCK()
    chapters.replay.stage(folder, sources)
    processes = row["processes"] = []
    bench.run([engine, "-interaction=nonstopmode", "-halt-on-error", "-file-line-error",
               "-no-shell-escape", "--nosocket", "-recorder", "-jobname=main", r"\input{main.tex}"],
              folder, processes)
    log = (folder / "main.log").read_text(errors="replace")
    require(not bench.REPEAT.search(log) and not bench.BAD.search(log), "Unsettled direct input")
    row.update(passes=1, ms=session.elapsed(start), aux=bench.auxiliary_state(folder))


def command_order(plain, direct):
    # A command-line \input opens main.tex after format startup Lua. Require
    # precisely this relocation, with no other omissions, insertions or swaps.
    files = plain["files"]
    require(files == direct["files"] and plain["log_fonts"] == direct["log_fonts"], "Changed inputs")
    expected = list(plain["recorder_order"])
    main = next(i for i, f in enumerate(files) if f["scope"] == "project" and f["name"] == "main.tex")
    cls = next(i for i, f in enumerate(files) if f["name"] == "article.cls")
    require(expected.count(main) == 1 and expected[1] == main and files[expected[0]]["kind"] == "format",
            "Unexpected main input")
    expected.remove(main)
    expected.insert(expected.index(cls), main)
    require(expected == direct["recorder_order"], "Unexpected command-line read order")


def once_control(out, original, seed, after, report, published):
    # An unrelated graph with a different chapter count and preamble.
    root = out / "single"
    root.mkdir()
    stable = root / "settled"
    chapters.full(original, stable, seed, {})
    chapters.full(original, stable, seed, {}, retained=True)
    entry = report["single"] = chapters.provenance(seed, after, "new-graph")
    data = entry["builds"]
    result = data["session"] = {}
    worker = root / "worker"
    reason = chapters.resume(original["candidate"], worker, stable, seed, after, result)
    if reason:
        worker = chapters.full(original, root / "fallback", after, result)
        result.update(decision="fallback", reason=reason)
    order = chapters.local_order(stable)
    saved = native.sha(published.pdf)
    request = published.begin(after)
    cancel = report["cancel"] = {}
    verdict = chapters.resume(original["candidate"], root / "cancel", stable, seed, after, cancel, cancel=True)
    published.cancel(request)
    require(verdict == "cancelled" and cancel["exit"] and native.sha(published.pdf) == saved,
            f"Cancellation was not isolated {verdict} {order}")
    evidence = {}
    for role, dest in (("session", worker), ("clean", root / "clean"),
                       ("plain", root / "plain"), ("retained", stable)):
        if role == "clean":
            direct_input(original["reference"], dest, after, data.setdefault(role, {}))
        elif role != "session":
            chapters.full(original, dest, after, data.setdefault(role, {}), retained=role == "retained")
        chapters.sample(dest, after, data[role], report, evidence.setdefault(role, []))
    require(not reason, f"Single-use resume failed {reason}")
    chapters.replay.compare(entry, report, evidence, "plain", ["retained"])
    chapters.replay.compare(entry, report, evidence, "clean", ["session"])
    require(not bench.differences(data["plain"], data["clean"]) and
            data["plain"]["local_order"] == data["clean"]["local_order"] and
            data["retained"]["local_order"] == result["local_order"] == order, "Changed article or aux order")
    command_order(*(report["manifests"][data[k]["manifest_sha256"]] for k in ("plain", "clean")))
    published.commit(published.begin(after), entry, worker)
    require(native.sha(published.pdf) == result["pdf_sha256"], "Published stale result")
    error = {**after, "delta.tex": b"\\BadDeltaRevision\n"}
    token = published.begin(error)
    try:
        chapters.full(original, root / "error", error, {})
    except RuntimeError as exc:
        require("delta.tex:1:" in str(exc) and "Undefined control sequence" in str(exc),
                "Incorrect failure location")
        published.cancel(token)
        require(native.sha(published.pdf) == result["pdf_sha256"], "Lost successful PDF")
        report["diagnostic"] = "delta.tex:1"
    else:
        raise RuntimeError("Missed chapter error")


def run(args):
    twins = args.twins.resolve()
    original, build = chapters.check_twins.verify_install(twins)
    paths, _, engine = session.engines(twins, args.session.resolve())
    out = native.destination(args.output)
    manager, compiler = session.build_manager(out)
    report = bench.report_header(paths, 120, "chapters")
    report.update(checked=False, edits=[], manifests={}, build=build, experiment=engine, manager=compiler)
    try:
        seed = notebook()
        warm_fonts(paths, out, report)
        pub = chapters.exercise(out / "series", paths, manager, report, seed, revisions(seed, args.extended))
        verify_controls(report, args.extended)
        if args.extended:
            number = next(i for i, e in enumerate(report["edits"]) if e["step"] == "callback")
            for label in ("clean", "retry"):
                log = out / "series" / f"{label}-{number}" / "main.log"
                require("NOVA CALLBACK ACTIVE" in log.read_text(errors="replace"), "Inactive callback")
        other = article({"willow.tex": b"Cool water.\n", "delta.tex": b"Sandy floor.\n"}, math=True)
        once_control(out, original, other, {**other, "delta.tex": b"A floor of fine gravel.\n"}, report, pub)
        require(session.engines(twins, args.session.resolve())[1:] == (build, engine), "Engine changed")
        report["checked"] = True
        print("Verified chapter replay, one-use, cancellation and error", report["cost"], flush=True)
    finally:
        bench.save_report(report, out / "chapters.json")


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--output", type=Path, required=True)
    args.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    args.add_argument("--session", type=Path, default=native.ROOT / "out/session")
    args.add_argument("--extended", action="store_true")
    run(args.parse_args())
