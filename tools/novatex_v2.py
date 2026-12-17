#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Optional, serial V2 host for a trusted self-contained Linux project."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

if __package__:
    from . import bench, build_v2, review_corpus, v2_state
else:
    import bench
    import build_v2
    import review_corpus
    import v2_state

clock = time.monotonic_ns
FLAGS = ("--progname=lualatex", "--fmt=lualatex", "-interaction=nonstopmode", "-halt-on-error",
         "-file-line-error", "-no-shell-escape", "--nosocket", "-recorder")
AUX = bench.AUX + (".nav", ".snm")
RESERVED = AUX + (".log", ".fls", ".pdf", ".blg")


def sources(root, entry):
    if not root.is_dir() or not (entry == Path(entry).name and entry.endswith(".tex") and
                                 not entry.startswith(("-", ".")) and "\n" not in entry):
        raise ValueError("Expected a root-level TeX entry")
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("Expected regular local inputs")
        if path.is_file():
            name = path.relative_to(root).as_posix()
            if name in {Path(entry).stem+ext for ext in RESERVED}:
                raise ValueError("Source collides with delivery")
            result[name] = path.read_bytes()
    if entry not in result:
        raise ValueError("Missing entry")
    return result


def auxiliary(folder):
    return {p.relative_to(folder).as_posix(): build_v2.native.sha(p)
            for p in folder.rglob("*") if p.suffix in AUX and p.is_file()}


def synchronize(live, before, current):
    for name in before:
        target = live/name
        if target.is_symlink() or not target.is_file() or target.read_bytes() != before[name]:
            raise ValueError("Previous source changed in working directory")
        if name not in current:
            target.unlink()
    for name, data in current.items():
        target = live/name
        if name not in before and (target.exists() or target.is_symlink()):
            raise ValueError("New input shadows generated output")
        if before.get(name) != data:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)


def remaining(deadline):
    seconds = (deadline-clock()) / 1e9
    if seconds <= 0:
        raise TimeoutError("Revision deadline exceeded")
    return seconds


def invoke(command, cwd, env, deadline, session=None):
    cfg, fds = session.begin(env) if session else (env, ())
    with subprocess.Popen(command, env=cfg, cwd=cwd, pass_fds=fds, start_new_session=True,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT) as child:
        try:
            raw, _ = child.communicate(timeout=remaining(deadline))
        except BaseException:
            if child.poll() is None:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            child.wait()
            raise
    if child.returncode:
        raise RuntimeError(raw[-3000:].decode(errors="replace"))
    if session:
        session.finish()
    return raw


def build(engine, folder, entry, env, session, deadline, *, execute=None):
    """Converge on the actual set of auxiliary files. Never replay side effects."""
    stem = Path(entry).stem
    previous = auxiliary(folder)
    records = []
    bibliography = None
    for _ in range(bench.MAX_PASSES):
        pdf = folder/(stem+".pdf")
        log = folder/(stem+".log")
        for path in (pdf, log):
            path.unlink(missing_ok=True)
        start = clock()
        raw = (execute or invoke)([engine, *FLAGS, entry], folder, env, deadline, session)
        text = log.read_text(errors="replace")
        if issue := bench.BAD.search(text):
            raise ValueError(text[issue.start():].splitlines()[0])
        audit = [line.decode(errors="replace") for line in raw.splitlines()
                 if line.startswith((b"NV2 ", b"NovaTeX V2 fallback"))]
        records.append(dict(tool="lualatex", ns=clock()-start, audit=audit))
        if (folder/(stem+".bcf")).exists():
            raise ValueError("External Biber step is unsupported")
        aux = folder/(stem+".aux")
        directives = [line for line in aux.read_bytes().splitlines()
                      if line.startswith((br"\bibdata", br"\citation", br"\bibstyle"))] if aux.exists() else []
        if any(line.startswith(br"\bibdata") for line in directives) and directives != bibliography:
            start = clock()
            invoke(["bibtex", stem], folder, env, deadline)
            if "Warning--" in (folder/(stem+".blg")).read_text(errors="replace"):
                raise ValueError("BibTeX warning")
            bibliography = directives
            records.append(dict(tool="bibtex", ns=clock()-start))
        if not pdf.is_file() or not pdf.stat().st_size:
            raise ValueError("No complete PDF")
        current = auxiliary(folder)
        if current == previous and not bench.REPEAT.search(text):
            return pdf, records
        previous = current
    raise ValueError("Unresolved references or unstable auxiliary files")


def checked(data):
    if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
        raise ValueError("Incomplete PDF")
    with bench.pdf_semantics.pymupdf.open(stream=data, filetype="pdf") as doc:
        if doc.is_repaired or doc.needs_pass or not doc.page_count:
            raise ValueError("Unreadable PDF")
        return doc.page_count


class Job:
    def __init__(self, root, entry, output, engine, env, modules):
        self.root, self.entry, self.engine = root.resolve(), entry, engine.resolve()
        self.env = env
        output = output.resolve()
        if self.root.is_relative_to(output) or output.is_relative_to(self.root):
            raise ValueError("Use separate project and output directories")
        sources(self.root, entry)
        self.session = v2_state.Session(modules)
        output.mkdir(parents=True, exist_ok=True)
        self.target = output/(Path(entry).stem+".pdf")
        if self.target.exists() or self.target.is_symlink():
            raise ValueError("Output already exists")
        self.tmp = tempfile.TemporaryDirectory(dir=output)
        self.live = Path(self.tmp.name)/"build"
        self.live.mkdir()
        self.before = {}
        self.last = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.session.close()
        self.tmp.cleanup()

    def compile(self, current, deadline):
        return build(self.engine, self.live, self.entry, self.env, self.session, deadline)

    def deliver(self, timeout=240, expected=None):
        start = clock()
        deadline = start + int(1e9*timeout)
        try:
            current = sources(self.root, self.entry)
            revision = review_corpus.revision(current)
            if expected is not None and revision != expected:
                raise ValueError("Stale request")
            synchronize(self.live, self.before, current)
            pdf, records = self.compile(current, deadline)
            data = pdf.read_bytes()
            pages = checked(data)
            digest = bench.sha(data)
            pending = Path(self.tmp.name)/"pending"
            with pending.open("xb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            if any((self.live/name).read_bytes() != value for name, value in current.items()):
                raise ValueError("Modified staged input")
            if sources(self.root, self.entry) != current:
                raise ValueError("Input changed during build")
            if self.target.is_symlink() or (self.last is not None and
                    (not self.target.is_file() or build_v2.native.sha(self.target) != self.last)):
                raise ValueError("Output ownership changed")
            remaining(deadline)
            if self.last is None:
                os.link(pending, self.target)
                pending.unlink()
            else:
                os.replace(pending, self.target)
            self.last, self.before = digest, current
            return dict(revision=revision, output=self.target.name, sha256=digest,
                        pages=pages, records=records, ns=clock()-start, state=self.session.resident_bytes())
        except BaseException:
            self.session.close()
            raise


def main(args):
    twins, variant = args.twins.resolve(), args.variant.resolve()
    build_v2.verify(twins, variant)
    settings, _ = build_v2.native.runtime(twins, create=False)
    engine = variant/"novatex-v2"
    # Keep the locked format and search configuration while giving each
    # session its own private home, logs and Lua writes.
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        shutil.copytree(twins/"cache", work/"cache")
        cfg = {k: v for k, v in os.environ.items() if k in
               ("PATH", "TEXMFHOME", "SOURCE_DATE_EPOCH", "FORCE_SOURCE_DATE", "TZ", "LANG")}
        cache = str(work/"cache")
        cfg.update(settings)
        cfg.update(HOME=temp, TMPDIR=temp, TEXMFVAR=cache, TEXMFCACHE=cache, XDG_CACHE_HOME=cache)
        with Job(args.project, args.entry, args.output, engine, cfg, args.modules) as job:
            if args.stream:
                for line in sys.stdin:
                    request = json.loads(line)
                    if (not isinstance(request, dict) or set(request) != {"revision"}
                            or not isinstance(request["revision"], str)
                            or not re.fullmatch(r"[0-9a-f]{64}", request["revision"])):
                        raise ValueError("Expected revision")
                    print(json.dumps(job.deliver(args.timeout, request["revision"])), flush=True)
            else:
                print(json.dumps(job.deliver(args.timeout)))


def cancelled(signum, frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("twins", "variant", "project", "output"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--entry", default="main.tex")
    parser.add_argument("--modules", default="")
    parser.add_argument("--timeout", type=float, default=240)
    parser.add_argument("--stream", action="store_true", help='one {"revision": "..."} per line')
    signal.signal(signal.SIGTERM, cancelled)
    try:
        main(parser.parse_args())
    except KeyboardInterrupt:
        sys.exit(130)
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
