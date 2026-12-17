#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile a trusted, self-contained TeX Live project in private copies."""

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from xml.etree.ElementTree import ParseError

VERSION = "0.1.dev0"
SUFFIXES = (".aux", ".toc", ".lof", ".lot", ".out", ".fls", ".log", ".synctex.gz", ".bcf", ".blg")
DISABLE = ("NOVATEX_PROFILE", "NOVATEX_SESSION", "NOVATEX_FORMAT", "NOVATEX_TOKENS", "NOVATEX_NODES",
           "NOVATEX_DISPATCH", "NOVATEX_READAHEAD", "NOVATEX_ARGUMENT")


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for data in iter(lambda: f.read(262144), b""):
            h.update(data)
    return h.hexdigest()


def check(condition, explanation):
    if not condition:
        raise RuntimeError(explanation)


def snapshot(root, job):
    paths = {}
    for directory, names, files in os.walk(root, onerror=fail):
        names[:] = sorted(n for n in names if n not in (".git", ".svn", ".hg"))
        for name in names + sorted(files):
            source = Path(directory) / name
            check(not source.is_symlink(), f"Unsupported symlink {name}")
            if name in names:
                continue
            check(source.is_file(), "Expected regular project files")
            if name.endswith(SUFFIXES) or source == root / (job + ".pdf"):
                continue
            paths[source.relative_to(root)] = digest(source)
    return paths


def fail(exc):
    raise exc


def check_runtime(bench):
    bench.ENV.clear()
    bench.ENV.update(os.environ)
    for name in DISABLE:
        bench.ENV.pop(name, None)
    tools = {}
    for name in ("lualatex", "pdftoppm", "pdftotext", "pdfinfo"):
        path = bench.executable(name)
        proc = subprocess.run([path, "--version" if name == "lualatex" else "-v"],
                              capture_output=True, env=bench.ENV, check=True, timeout=15)
        lines = (proc.stdout or proc.stderr).decode(errors="replace").splitlines()
        check(lines, f"No version reported for {name}")
        version = lines[0]
        tools[name] = dict(version=version, sha256=digest(Path(path)))
    return dict(version=VERSION, tools=tools, pdf_readers=bench.pdf_semantics.VERSIONS)


def build(bench, engine, root, files, entry, folder, deadline):
    folder.mkdir()
    job = entry.stem
    for name, expected in files.items():
        dest = folder / name
        dest.parent.mkdir(exist_ok=True, parents=True)
        shutil.copy2(root / name, dest)
        check(digest(dest) == expected, "Source changed during copy")
    pdf = folder / (job + ".pdf")
    log = folder / (job + ".log")
    before = None
    times = []
    for _ in range(bench.MAX_PASSES):
        start = time.monotonic()
        pdf.unlink(missing_ok=True)
        log.unlink(missing_ok=True)
        check(start < deadline, "Build deadline expired")
        proc = subprocess.run([engine, "-interaction=nonstopmode", "-halt-on-error", "-file-line-error",
                               "-no-shell-escape", "--nosocket", "-recorder", "./" + entry.name],
                              cwd=folder, env=bench.ENV, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=deadline-start)
        times.append(round(1000*(time.monotonic()-start), 3))
        if proc.returncode:
            raise RuntimeError(proc.stdout.decode(errors="replace")[-1400:])
        text = log.read_text(errors="replace")
        if issue := bench.BAD.search(text):
            raise RuntimeError(text[issue.start():].splitlines()[0])
        check(not re.search(r"Please .*run Biber|No file .+\.bbl", text, re.I),
              "Bibliography preprocessing required")
        aux = {p.relative_to(folder).as_posix(): digest(p) for p in folder.rglob("*")
               if p.is_file() and p.suffix in bench.AUX}
        if aux == before and not bench.REPEAT.search(text):
            break
        before = aux
    else:
        raise RuntimeError("Unresolved references or unstable auxiliary files")
    check(pdf.is_file() and not pdf.is_symlink(), "Missing complete PDF")
    check(all(digest(folder / k) == v for k, v in files.items()), "Build modified its inputs")
    result = bench.fingerprint(pdf, 120)
    with bench.pdf_semantics.pymupdf.open(pdf) as doc:
        glyphs = [bench.measurements.digest(bench.pdf_semantics.glyph_trace(page)) for page in doc]
    generated = {p.relative_to(folder).as_posix(): digest(p) for p in folder.rglob("*")
                 if p.is_file() and p.relative_to(folder) not in files and p not in (log, pdf)
                 and p.suffix != ".fls"}
    manifest = bench.measurements.tex_inputs(folder, jobname=job, all_recorded=True)
    check(any(f["kind"] == "format" for f in manifest["files"]), "Missing format recording")
    warnings = [s for s in text.splitlines() if "Warning:" in s or "Underfull " in s]
    result.update(aux=aux, glyphs=glyphs, generated=generated, manifest=manifest, passes_ms=times,
                  warnings=warnings)
    return result, pdf


def compare(bench, a, b):
    return bench.differences(a, b) + [k for k in ("glyphs", "generated", "manifest", "warnings")
                                      if a[k] != b[k]]


def compile_entry(bench, args, runtime, root, output):
    start = time.monotonic()
    deadline = start + args.timeout
    original = bench.executable("lualatex")
    job = args.entry.stem
    files = snapshot(root, job)
    check(Path(args.entry.name) in files, "Missing source")
    revision = bench.measurements.digest(sorted((p.as_posix(), h) for p, h in files.items()))
    note = dict(version=VERSION, revision=revision, mode="full", verified=False)
    with tempfile.TemporaryDirectory(dir=output) as d:
        work = Path(d)

        def run(name, engine):
            print("Building", name, file=sys.stderr)
            return build(bench, engine, root, files, args.entry, work / name, deadline)

        ref, _ = run("clean", original)
        trial = None
        if args.candidate:
            try:
                engine = bench.executable(args.candidate)
                binary = digest(Path(engine))
                trial, pdf = run("candidate", engine)
                differences = compare(bench, ref, trial)
                check(not differences, "Differences " + ", ".join(differences))
                check(binary == digest(Path(engine)), "Candidate changed")
                note.update(mode="candidate", candidate_sha256=binary)
            except (RuntimeError, OSError, ValueError, ParseError) as exc:
                trial = None
                note.update(mode="full-fallback", reason=str(exc))
                print("Falling back to TeX Live", str(exc), file=sys.stderr)
        if trial is None:
            trial, pdf = run("full", original)
            check(not compare(bench, ref, trial), "Independent original output did not repeat")
        check(runtime == check_runtime(bench), "Local TeX or PDF tools changed")
        for item, directory in [(ref, "clean"), (trial, "candidate" if note["mode"] == "candidate" else "full")]:
            folder = work / directory
            check(bench.measurements.tex_inputs(folder, jobname=job, all_recorded=True) == item["manifest"],
                  "Resource changed before publication")
            check(digest(folder / pdf.name) == item["pdf_sha256"], "PDF changed before publication")
            check(all(digest(folder / p) == h for p, h in item["generated"].items()),
                  "Auxiliary changed before publication")
        check(snapshot(root, job) == files, "Source revision changed")
        check(time.monotonic() < deadline, "Deadline before publication")
        os.replace(pdf, output / pdf.name)
        note.update(verified=True, output=pdf.name, sha256=trial["pdf_sha256"], pages=len(trial["pages"]),
                    clean_passes_ms=ref["passes_ms"], passes_ms=trial["passes_ms"], warnings=trial["warnings"],
                    engine=runtime["tools"]["lualatex"], inputs=bench.measurements.digest(trial["manifest"]),
                    elapsed_ms=round(1000*(time.monotonic()-start), 3))
        return note


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--version", action="version", version="novatex-dev " + VERSION)
    cli.add_argument("--doctor", action="store_true", help="Check installed LuaLaTeX and PDF readers")
    cli.add_argument("entry", nargs="?", type=Path, help="trusted .tex entry, project rooted in its parent")
    cli.add_argument("--output", type=Path, help="dedicated output directory outside the project")
    cli.add_argument("--timeout", type=int, default=180, help="whole request deadline in seconds")
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--candidate", help="optional trusted LuaLaTeX-compatible executable")
    group.add_argument("--full", action="store_true", help="use only local TeX Live (default)")
    args = cli.parse_args()
    if __package__:
        from . import bench
    else:
        import bench
    runtime = check_runtime(bench)
    if args.doctor:
        print(json.dumps(runtime, indent=2))
        return
    if not args.entry or not args.output or args.timeout <= 0 or args.entry.suffix != ".tex":
        cli.error("Supply a .tex entry, --output and a positive deadline")
    check(not args.entry.is_symlink() and args.entry.is_file(), "Expected regular document")
    check(not args.output.is_symlink(), "No symlink output directories")
    root = args.entry.resolve().parent
    output = args.output.resolve()
    check(not output.is_relative_to(root) and not root.is_relative_to(output),
          "Use a separate output directory outside the project")
    name = args.entry.stem + ".pdf"
    stamp = output / ".novatex-project"
    identity = hashlib.sha256(str(args.entry.resolve()).encode()).hexdigest()
    if not output.exists():
        output.mkdir(mode=0o700)
        with stamp.open("x", encoding="ascii") as f:
            f.write(identity)
    check(stamp.is_file() and not stamp.is_symlink() and stamp.read_text(encoding="ascii") == identity
          and all(p.name in (stamp.name, name) and p.is_file() and not p.is_symlink() for p in output.iterdir()),
          "Output is busy or belongs to another project")
    lock = output / ".busy"
    with lock.open("x"):
        pass
    try:
        print(json.dumps(compile_entry(bench, args, runtime, root, output)))
    finally:
        lock.unlink()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError, ParseError) as error:
        sys.exit(str(error))
