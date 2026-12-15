#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exclusive installed CLI phases for diagnostics only. No timing pairs use this entry."""

from collections import Counter
from concurrent.futures import Future
from contextlib import contextmanager
from decimal import Decimal
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time


def fork_cost(lines):
    """Match the parent's most recent reset, clone and successful wait4."""
    stamp = pid = parts = None
    for line in lines:
        head = re.match(r"^(\d+\.\d+) (\w+)\(", line)
        span = re.search(r"\s+= (\d+) <(\d+\.\d+)>$", line)
        if not head or not span:
            continue
        now, duration = (int(Decimal(s)*10**9) for s in (head[1], span[2]))
        if head[2] == "ftruncate" and stamp is None:
            stamp = now
            pid = parts = None
        if head[2] in ("clone", "clone3", "fork") and stamp is not None:
            begin, end, pid = now, now+duration, span[1]
        if head[2] == "wait4" and stamp is not None and span[1] == pid:
            parts = dict(reset=begin-stamp, fork=end-begin, child=now+duration-end)
            stamp = None
    return parts


class Clock:
    def __init__(self):
        self.local = threading.local()
        self.wall = Counter()
        self.background = Counter()
        self.bytes = Counter()
        self.wall_start = self.last = time.perf_counter_ns()
        self.local.phase = "startup"
        self.missing = 0

    def change(self, name):
        now = time.perf_counter_ns()
        previous = getattr(self.local, "phase", None)
        if previous:
            if threading.current_thread() is threading.main_thread():
                self.wall[previous] += now-self.last
            else:
                self.background[previous] += now-self.local.last
        if threading.current_thread() is threading.main_thread():
            self.last = now
        self.local.phase, self.local.last = name, now
        return previous

    @contextmanager
    def charge(self, name):
        previous = self.change(name)
        try:
            yield
        finally:
            self.change(previous)

    def wrap(self, ns, name, label):
        original = ns[name] if isinstance(ns, dict) else getattr(ns, name)

        def measured(*args, **kwargs):
            category = label(*args, **kwargs) if callable(label) else label
            with self.charge(category):
                result = original(*args, **kwargs)
                if name == "read_bytes":
                    self.bytes[category] += len(result)
                return result

        if isinstance(ns, dict):
            ns[name] = measured
        else:
            setattr(ns, name, measured)

    def report(self):
        self.change(None)
        total = self.last-self.wall_start
        if sum(self.wall.values()) != total or min(self.wall.values()) < 0:
            raise RuntimeError("Non-exclusive phase accounting")
        data = dict(wall_ns=total, ns=dict(self.wall), parallel_work_ns=dict(self.background),
                    read_bytes=dict(self.bytes), missing_splits=self.missing)
        self.wall.clear()
        self.background.clear()
        self.bytes.clear()
        self.missing = 0
        return data


def instrument(app):
    import bench
    import novatex_prefix as prefix
    import novatex_state as state
    clock = Clock()
    wrap = clock.wrap
    for name, label in (("compile_entry", "checks"), ("check_runtime", "tools"),
                        ("snapshot", "snapshot"), ("build", "stage"), ("digest", "file_hash")):
        wrap(app, name, label)
    wrap(state, "sha", "file_hash")
    wrap(state, "resources", "paths")
    if hasattr(state, "search"):
        wrap(state, "search", "lookup")
    wrap(state, "local_files", "inventory")
    wrap(state, "admitted", "grammar")
    for name in ("select", "prepare", "remember"):
        wrap(state.Session, name, "evidence")
    wrap(bench.measurements, "tex_inputs", "manifest")
    wrap(bench.measurements, "sha", "file_hash")
    wrap(bench, "fingerprint", "pdf")
    wrap(bench.pdf_semantics, "glyph_trace", "glyphs")
    wrap(Path, "read_bytes", "read")
    wrap(os, "replace", "replace")
    wrap(tempfile.TemporaryDirectory, "cleanup", "cleanup")
    wrap(state.Session, "drop", "cleanup")
    wrap(prefix.Worker, "close", "cleanup")
    wrap(prefix.Worker, "start", "prepare")

    def process(argv, *args, **kwargs):
        if "-recorder" in argv:
            return "ordinary"
        if "-all" in argv:
            return "lookup"
        if "-v" in argv or "--version" in argv:
            return "tools"
        return "raster" if Path(argv[0]).name == "pdftoppm" else "pdf"

    wrap(subprocess, "run", process)
    def waiting(*args, **kwargs):
        phase = getattr(clock.local, "phase", None)
        return "wait" if phase == "stage" else "lookup" if phase == "lookup" else "tools"

    wrap(Future, "result", waiting)
    run = prefix.Worker.run
    start = prefix.Worker.start
    path = Path(os.environ["NOVATEX_PROBE_LOG"])

    def traced(worker, argv, *args):
        trace = ["strace", "-qq", "-ttt", "-T", "-e", "trace=clone,clone3,fork,ftruncate,wait4",
                 "-o", str(path)]
        return start(worker, trace + argv, *args)

    def replay(worker, *args):
        with clock.charge("resume"):
            run(worker, *args)
        with clock.charge("probe"):
            parts = fork_cost(path.read_text().splitlines())
            if parts and sum(parts.values()) <= clock.wall["resume"] and min(parts.values()) >= 0:
                clock.wall["resume"] -= sum(parts.values())
                clock.wall.update(parts)
            else:
                clock.missing += 1

    prefix.Worker.start, prefix.Worker.run = traced, replay
    stream = sys.stdin

    def requests():
        for line in stream:
            before = clock.change("protocol")
            if not before:
                clock.wall_start = clock.last
            yield line

    sys.stdin = requests()
    return clock.report


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import trace_preview
    trace_preview.run(instrument)
