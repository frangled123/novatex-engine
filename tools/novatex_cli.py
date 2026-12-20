#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile a trusted, self-contained TeX Live project in private copies."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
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

VERSION = "0.1.dev7"
SUFFIXES = (".aux", ".toc", ".lof", ".lot", ".out", ".fls", ".log", ".synctex.gz", ".bcf", ".blg")
DISABLE = ("NOVATEX_PROFILE", "NOVATEX_SESSION", "NOVATEX_FORMAT", "NOVATEX_TOKENS", "NOVATEX_NODES",
           "NOVATEX_DISPATCH", "NOVATEX_READAHEAD", "NOVATEX_ARGUMENT", "NOVATEX_SLOTS",
           "NOVATEX_PREFIX_BYTES", "NOVATEX_PREFIX_JOB")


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


def check_runtime(bench, overlap=False, installation=None):
    bench.ENV.clear()
    bench.ENV.update(os.environ)
    for name in DISABLE:
        bench.ENV.pop(name, None)
    if installation:
        installation.check()
        bench.ENV.update(installation.settings)

    def probe(name):
        path = installation.launcher if installation and name == "lualatex" else bench.executable(name)
        proc = subprocess.run([path, "--version" if name == "lualatex" else "-v"],
                              capture_output=True, env=bench.ENV, check=True, timeout=15)
        lines = (proc.stdout or proc.stderr).decode(errors="replace").splitlines()
        check(lines, f"No version reported for {name}")
        version = lines[0]
        item = dict(version=version, sha256=digest(Path(path)))
        if installation and name == "lualatex":
            item["binary_sha256"] = installation.binary
        return name, item

    names = ("lualatex", "pdftoppm", "pdftotext", "pdfinfo")
    if overlap:
        with ThreadPoolExecutor(max_workers=len(names)) as pool:
            tools = dict(pool.map(probe, names))
    else:
        tools = dict(map(probe, names))
    return dict(version=VERSION, tools=tools, pdf_readers=bench.pdf_semantics.VERSIONS)


def check_request(deadline, cancel):
    check(time.monotonic() < deadline, "Build deadline expired")
    check(not cancel or not os.path.lexists(cancel), "Build cancelled")


def ordinary_aux(folder, entry, aux):
    """One pass for a literal article with no lookup or previous-run consumers."""
    source = (folder / entry.name).read_text(encoding="utf-8", errors="replace")
    if not re.fullmatch(r"\s*\\documentclass\{article\}\s*\\begin\{document\}"
                        r"[\w\s.,:!?()=+\-]*\\end\{document\}\s*", source):
        return False
    name = entry.stem + ".aux"
    return set(aux) == {name} and bool(re.fullmatch(
        rb"\\relax\s*(?:\\gdef\s*\\@abspage@last\{\d+\}\s*)?", (folder / name).read_bytes()))


def pass_reason(bench, before, aux, log, simple):
    if bench.REPEAT.search(log):
        return "rerun-requested"
    if before is None:
        return "plain-article" if simple else "establish-aux"
    return "stable" if before == aux else "aux-changed"


def build(bench, engine, root, files, entry, folder, deadline, *, calls, cancel=None, normal=False,
          retained=None, observe=None, worker=None, replay=None, seed=None):
    continuing = retained is not None and seed is None
    folder.mkdir(exist_ok=continuing)
    job = entry.stem
    for name, expected in files.items():
        dest = folder / name
        dest.parent.mkdir(exist_ok=True, parents=True)
        if continuing:
            if digest(dest) == expected:
                continue
            if not worker or dest != worker.entry:
                dest.unlink()
        shutil.copy2(root / name, dest)
        check(digest(dest) == expected, "Source changed during copy")
    if seed is not None:
        aux = folder / (job + ".aux")
        check(worker is None and retained == {aux.name: hashlib.sha256(seed).hexdigest()}, "Invalid layout seed")
        with aux.open("xb") as stream:
            stream.write(seed)
        check(digest(aux) == retained[aux.name], "Layout seed changed during copy")
    pdf = folder / (job + ".pdf")
    log = folder / (job + ".log")
    before = retained
    times = []
    for index in range(bench.MAX_PASSES):
        start = time.monotonic()
        active = worker if before is not None else None
        pdf.unlink(missing_ok=True)
        if not active or not active.process:
            log.unlink(missing_ok=True)
        check_request(deadline, cancel)
        call = dict(stage=folder.name, number=index+1, reason="initial" if not index else calls[-1]["end"],
                    end="failed")
        calls.append(call)
        try:
            argv = [engine, "-interaction=nonstopmode", "-halt-on-error", "-file-line-error",
                    "-no-shell-escape", "--nosocket", "-recorder", "./" + entry.name]
            if active:
                active.run(argv, bench.ENV, lambda: check_request(deadline, cancel), replay, before)
            else:
                proc = subprocess.run(argv, cwd=folder, env=bench.ENV, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=deadline-start)
        finally:
            call["ms"] = round(1000*(time.monotonic()-start), 3)
            times.append(call["ms"])
        check_request(deadline, cancel)
        if not active and proc.returncode:
            raise RuntimeError(proc.stdout.decode(errors="replace")[-1400:])
        text = log.read_text(errors="replace")
        if issue := bench.BAD.search(text):
            raise RuntimeError(text[issue.start():].splitlines()[0])
        check(not re.search(r"Please .*run Biber|No file .+\.bbl", text, re.I),
              "Bibliography preprocessing required")
        aux = {p.relative_to(folder).as_posix(): digest(p) for p in folder.rglob("*")
               if p.is_file() and p.suffix in bench.AUX}
        call["end"] = pass_reason(bench, before, aux, text,
                                  normal and not index and ordinary_aux(folder, entry, aux))
        if call["end"] in ("plain-article", "stable"):
            break
        if active:
            # The snapshot has already consumed the old .aux. Repeat normally
            # on the newly written bytes and prepare again on the next edit.
            worker.close()
            worker = None
            replay["retired"] = call["end"]
        before = aux
    else:
        raise RuntimeError("Unresolved references or unstable auxiliary files")
    check(pdf.is_file() and not pdf.is_symlink(), "Missing complete PDF")
    check(all(digest(folder / k) == v for k, v in files.items()), "Build modified its inputs")
    inspect = time.monotonic()
    # The observer only reads this completed pass. Join even on a PDF error,
    # before any replacement, cleanup or change to the runtime environment.
    pending = observe() if observe else None
    try:
        result = bench.fingerprint(pdf, 120)
        with bench.pdf_semantics.pymupdf.open(pdf) as doc:
            glyphs = [bench.measurements.digest(bench.pdf_semantics.glyph_trace(page)) for page in doc]
    finally:
        wait = time.monotonic()
        if pending is not None:
            observation = pending.result()
    if pending is not None:
        result["observation"] = observation
        result["join_ms"] = round(1000*(time.monotonic()-wait), 3)
    generated = {p.relative_to(folder).as_posix(): digest(p) for p in folder.rglob("*")
                 if p.is_file() and p.relative_to(folder) not in files and p not in (log, pdf)
                 and p.suffix != ".fls"}
    manifest = bench.measurements.tex_inputs(folder, jobname=job, all_recorded=True)
    check(any(f["kind"] == "format" for f in manifest["files"]), "Missing format recording")
    warnings = [s for s in text.splitlines() if "Warning:" in s or "Underfull " in s]
    result.update(aux=aux, glyphs=glyphs, generated=generated, manifest=manifest, passes_ms=times,
                  warnings=warnings, inspect_ms=round(1000*(time.monotonic()-inspect), 3))
    return result, pdf


def compare(bench, a, b):
    return bench.differences(a, b) + [k for k in ("glyphs", "generated", "manifest", "warnings")
                                      if a[k] != b[k]]


def compile_entry(bench, args, runtime, root, output, session=None, *, expected_sources=None):
    start = time.monotonic()
    deadline = start + args.timeout
    installation = session.installation if session else None
    original = installation.launcher if installation else bench.executable("lualatex")
    job = args.entry.stem
    files = snapshot(root, job)
    check(expected_sources is None or files == expected_sources, "Source revision changed during setup")
    check(Path(args.entry.name) in files, "Missing source")
    revision = bench.measurements.digest(sorted((p.as_posix(), h) for p, h in files.items()))
    calls = []
    note = dict(version=VERSION, revision=revision, mode="full", verified=False, calls=calls)
    with tempfile.TemporaryDirectory(dir=output) as d:
        work = Path(d)

        def run(name, engine, *, normal=False, retained=None, observe=None, seed=None):
            if session is None:
                print("Building", name, file=sys.stderr)
            return build(bench, engine, root, files, args.entry, work / name, deadline,
                         calls=calls, cancel=args.cancel_file, normal=normal, retained=retained, observe=observe,
                         worker=session.worker if session else None, replay=note.get("engine_session"), seed=seed)

        def publish(target, pdf, inspected):
            t = time.monotonic()
            check(runtime == check_runtime(bench, args.overlap_checks, installation), "Local TeX or PDF tools changed")
            for item, directory in inspected:
                folder = work / directory
                check(bench.measurements.tex_inputs(folder, jobname=job, all_recorded=True) == item["manifest"],
                      "Resource changed before publication")
                check(digest(folder / pdf.name) == item["pdf_sha256"], "PDF changed before publication")
                check(all(digest(folder / p) == h for p, h in item["generated"].items()),
                      "Auxiliary changed before publication")
                if "observation" in item:
                    session.validate(folder, pdf, item["observation"])
            check(snapshot(root, job) == files, "Source revision changed")
            if session:
                session.check_version()
            check_request(deadline, args.cancel_file)
            os.replace(pdf, target)
            item = inspected[-1][0]
            return dict(output=target.relative_to(output).as_posix(), sha256=item["pdf_sha256"],
                        pages=len(item["pages"]), passes_ms=item["passes_ms"], warnings=item["warnings"],
                        engine=runtime["tools"]["lualatex"], inputs=bench.measurements.digest(item["manifest"]),
                        inspect_ms=sum(r["inspect_ms"] for r, _ in inspected),
                        publish_ms=round(1000*(time.monotonic()-t), 3),
                        elapsed_ms=round(1000*(time.monotonic()-start), 3))

        if args.preview or args.native:
            mode = "preview" if args.preview else "native"
            side = output / ".novatex"
            side.mkdir(mode=0o700, exist_ok=True)
            target = side / (mode + ".pdf")
            folder, old = work / mode, None
            if session:
                check_request(deadline, args.cancel_file)
                folder, order, old = session.select(bench, root, args.entry, files, target, runtime, note)
                if note["decision"] == "result":
                    prior = old["result"]
                    check(runtime == check_runtime(bench, args.overlap_checks, installation), "Local tools changed")
                    session.check_version()
                    check(snapshot(root, job) == files, "Source revision changed")
                    check(digest(target) == prior["sha256"], "Draft changed")
                    check_request(deadline, args.cancel_file)
                    session.debt = max(0, session.debt + note["guard_ms"] - old["cold_ms"])
                    hit = {k: prior[k] for k in ("output", "sha256", "pages", "warnings", "engine", "inputs")}
                    hit.update(note)
                    return dict(hit, mode="preview", status="unverified", passes_ms=[], inspect_ms=0,
                                publish_ms=0, elapsed_ms=round(1000*(time.monotonic()-start), 3))
            def attempt():
                aux = old["aux"] if old else None
                seed = old.get("seed") if old else None
                if session and order and args.overlap_checks:
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        def observe():
                            return pool.submit(session.prepare, bench, folder, args.entry, files)
                        trial, pdf = run(folder, original, normal=True, retained=aux, observe=observe, seed=seed)
                    note["join_ms"] = trial["join_ms"]
                    return trial, pdf
                return run(folder, original, normal=True, retained=aux, seed=seed)

            if installation:
                try:
                    trial, pdf = attempt()
                except session.backend.Retire as exc:
                    session.drop()
                    check_request(deadline, args.cancel_file)
                    folder, order, old = work / mode, None, None
                    note.update(decision="cold", reason="engine-rejected", discarded_calls=len(calls))
                    note["engine_session"].update(decision="fallback", reason=str(exc))
                    trial, pdf = attempt()
            else:
                trial, pdf = attempt()
            result = dict(note, mode=mode, status="unverified" if args.preview else "native")
            if session:
                session.remember(bench, folder, args.entry, files, runtime, order, trial, result, old)
                if old and result.get("retired") == "incomplete-evidence":
                    # A lookup changed across the retained pass. Count that work,
                    # then build independently without any of its auxiliary files.
                    session.drop()
                    folder = work / mode
                    result.update(decision="cold", reason="post-pass-evidence", discarded_calls=len(calls))
                    if "seed" in old:
                        result["layout_aux"] = "discarded"
                    if installation:
                        result["engine_session"].update(decision="fallback", reason="post-pass-evidence")
                    trial, pdf = run(folder, original, normal=True)
            result.update(publish(target, pdf, [(trial, folder)]))
            if session:
                if not session.saved:
                    session.drop()
                result["elapsed_ms"] = round(1000*(time.monotonic()-start), 3)
            if not args.audit:
                return result
            # Synchronous audit has the same revision, lock and deadline as the draft.
            note["preview_ms"] = result["elapsed_ms"]
            print(json.dumps(result), file=sys.stderr, flush=True)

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
        directory = "candidate" if note["mode"] == "candidate" else "full"
        note.update(verified=True, status="verified", clean_passes_ms=ref["passes_ms"],
                    **publish(output / pdf.name, pdf, [(ref, "clean"), (trial, directory)]))
        return note


def serve(bench, args, root, output):
    if __package__:
        from . import novatex_state
    else:
        import novatex_state
    session = novatex_state.Session(output / ".novatex", args.engine_session, args.parallel_lookups, args.layout_aux)
    last = 0
    try:
        for line in sys.stdin:
            t = time.monotonic()
            seq = None
            try:
                seq = json.loads(line)
                check(type(seq) is int and last < seq, "Expected a newer positive request number")
                last = seq
                session.check_version()
                runtime = check_runtime(bench, args.overlap_checks, session.installation)
                result = compile_entry(bench, args, runtime, root, output, session)
            except (RuntimeError, OSError, ValueError, subprocess.SubprocessError, ParseError) as exc:
                session.drop()
                result = dict(status="failed", verified=False, error=str(exc)[-1400:])
            result.update(seq=seq, request_ms=novatex_state.elapsed(t))
            print(json.dumps(result), flush=True)
    finally:
        session.drop()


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
    group.add_argument("--native", action="store_true", help="ordinary local build, separate native.pdf")
    group.add_argument("--preview", action="store_true", help="unverified draft, separate preview.pdf")
    cli.add_argument("--audit", action="store_true", help="run the full check after emitting the draft")
    cli.add_argument("--overlap-checks", action="store_true",
                     help="overlap independent read-only checks in a single unverified build")
    cli.add_argument("--stable-session", action="store_true",
                     help="preview only, trusted immutable distribution, request numbers on stdin")
    cli.add_argument("--engine-session", type=Path, metavar="DIR",
                     help="stable preview using trusted Linux build_session output when eligible")
    cli.add_argument("--parallel-lookups", action="store_true",
                     help="split eligible engine-session search checks into three ordered groups")
    cli.add_argument("--layout-aux", action="store_true",
                     help="stable preview only, carry checked labels across static paragraph settings")
    cli.add_argument("--cancel-file", type=Path, help="stop at pass and publication boundaries if present")
    args = cli.parse_args()
    if args.parallel_lookups and not args.engine_session:
        cli.error("--parallel-lookups requires --engine-session")
    if args.engine_session:
        if not args.preview or args.audit:
            cli.error("Use --engine-session with --preview alone")
        args.stable_session = True
    if args.layout_aux and not args.stable_session:
        cli.error("--layout-aux requires a stable preview session")
    if args.overlap_checks and (not (args.native or args.preview) or args.audit):
        cli.error("--overlap-checks requires --preview or --native without audit")
    if args.audit and not args.preview:
        cli.error("--audit requires --preview")
    if args.stable_session and (not args.preview or args.audit):
        cli.error("Use --stable-session with --preview alone")
    if __package__:
        from . import bench
    else:
        import bench
    runtime = check_runtime(bench, args.overlap_checks)
    if args.doctor:
        print(json.dumps(runtime, indent=2))
        return
    if not args.entry or not args.output or args.timeout <= 0 or args.entry.suffix != ".tex":
        cli.error("Supply a .tex entry, --output and a positive deadline")
    with destination(args) as (root, output):
        if args.stable_session:
            serve(bench, args, root, output)
        else:
            print(json.dumps(compile_entry(bench, args, runtime, root, output)))


@contextmanager
def destination(args):
    """Bind the output directory and writer lock to one source entry."""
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
          and all(not p.is_symlink() and ((p.name in (stamp.name, name) and p.is_file())
                  or (p.name == ".novatex" and p.is_dir())) for p in output.iterdir()),
          "Output is busy or belongs to another project")
    lock = output / ".busy"
    with lock.open("x"):
        pass
    try:
        yield root, output
    finally:
        lock.unlink()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError, ParseError) as error:
        sys.exit(str(error))
