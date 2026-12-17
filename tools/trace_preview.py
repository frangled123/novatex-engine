#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Instrument a trusted local CLI archive in an isolated process. No project paths in counters."""

from collections import Counter
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import zipimport


class Phases:
    """Charge each interval between boundaries exactly once, including nested probes."""

    def __init__(self):
        self.ms = Counter()
        self.calls = Counter()
        self.read = Counter()
        self.phase = "startup"
        self.last = time.perf_counter_ns()

    def change(self, phase):
        now = time.perf_counter_ns()
        if self.phase:
            self.ms[self.phase] += now - self.last
        self.phase, self.last = phase, now

    @contextmanager
    def charge(self, phase):
        before = self.phase
        self.change(phase)
        self.calls[phase] += 1
        try:
            yield
        finally:
            self.change(before)

    def report(self):
        self.change(None)
        data = dict(ns=dict(self.ms), calls=dict(self.calls), binary_bytes=dict(self.read))
        self.ms.clear()
        self.calls.clear()
        self.read.clear()
        return data


def capture(app, report=None):
    """Expose only evidence already produced in both archives before cleanup."""
    build = app["build"]
    receipt = {}

    def observe(*args, **kwargs):
        row, pdf = build(*args, **kwargs)
        receipt.update(aux=row["aux"], generated=row["generated"])
        return row, pdf

    def emit(message, *args, **kwargs):
        if "file" not in kwargs:
            row = json.loads(message)
            if row.get("status") in ("unverified", "verified"):
                row.update(receipt)
                if report:
                    row["profile"] = report()
            message = json.dumps(row)
        print(message, *args, **kwargs)

    app.update(build=observe, print=emit)
    app["main"]()


def run(inspector=None):
    trace = Phases()
    # Only run our own archived CLI. Use its modules, including its PDF readers
    # and runtime checks. Do not enable timing instrumentation in timing pairs.
    receipts = sys.argv[1] == "--receipts"
    if receipts:
        del sys.argv[1]
    elif "--overlap-checks" in sys.argv:
        sys.exit("Exclusive phase tracing requires the serial path")
    program = str(Path(sys.argv[1]).resolve())
    sys.path.insert(0, program)
    sys.argv = [program, *sys.argv[2:]]
    code = zipimport.zipimporter(program).get_code("__main__")
    app = dict(__name__="editor", __package__=None, __file__=program)
    exec(code, app)
    if receipts:
        return capture(app, inspector(app) if inspector else None)
    import bench
    import novatex_state as state

    def wrap(namespace, name, label):
        original = namespace[name]

        def measured(*args, **kwargs):
            category = label(*args, **kwargs) if callable(label) else label
            with trace.charge(category):
                return original(*args, **kwargs)
        namespace[name] = measured

    def tool(argv, *args, **kwargs):
        if "--version" in argv or "-v" in argv:
            return trace.phase + ".version"
        if "-recorder" in argv:
            return "typeset"
        if "-all" in argv:
            return trace.phase + ".kpsewhich"
        return "pdf.process"

    # Account actual bytes returned to Python, including streaming digest reads.
    # This is not OS-level I/O and excludes reads inside external tools.
    opened = Path.open

    class Counted:
        def __init__(self, handle):
            self.handle = handle

        def read(self, *args, **kwargs):
            data = self.handle.read(*args, **kwargs)
            trace.read[trace.phase] += len(data)
            return data

        def __getattr__(self, name):
            return getattr(self.handle, name)

    @contextmanager
    def binary(handle):
        with handle:
            yield Counted(handle)

    def observe(path, mode="r", *args, **kwargs):
        handle = opened(path, mode, *args, **kwargs)
        return binary(handle) if mode == "rb" else handle

    def digest(path):
        if path.suffix in bench.AUX:
            return trace.phase + ".aux"
        return trace.phase + ".hash"

    Path.open = observe

    def scan(name, label):
        original = getattr(Path, name)

        def measured(*args, **kwargs):
            with trace.charge(label):
                entries = iter(original(*args, **kwargs))
            while True:
                with trace.charge(label):
                    entry = next(entries, None)
                if entry is None:
                    return
                yield entry

        setattr(Path, name, measured)

    scan("rglob", "work-scan")
    scan("iterdir", "directory-scan")
    wrap(app, "compile_entry", "publish")
    wrap(app, "check_runtime", lambda *_: "recheck" if trace.phase == "publish" else "runtime")
    wrap(app, "snapshot", "source")
    wrap(app, "build", "stage")
    wrap(app, "digest", digest)
    wrap(vars(os), "replace", "replace")
    wrap(vars(bench), "fingerprint", "pdf")
    wrap(vars(bench.pdf_semantics), "glyph_trace", "pdf.glyphs")
    wrap(vars(bench.measurements), "tex_inputs", lambda *a, **k: trace.phase + ".manifest")
    wrap(vars(subprocess), "run", tool)
    wrap(vars(state), "sha", digest)
    for name in ("select", "remember"):
        original = getattr(state.Session, name)
        methods = {name: original}
        wrap(methods, name, name)
        setattr(state.Session, name, methods[name])
    for name in ("local_files", "resources"):
        wrap(vars(state), name, lambda *a, _name=name, **k: trace.phase + "." + _name)

    def emit(message, *args, **kwargs):
        if "file" not in kwargs:
            row = json.loads(message)
            row["phases"] = trace.report()
            message = json.dumps(row)
        print(message, *args, **kwargs)

    def requests(stream):
        for line in stream:
            trace.change("protocol")
            yield line

    sys.stdin = requests(sys.stdin)
    app["print"] = emit
    app["main"]()


if __name__ == "__main__":
    run()
