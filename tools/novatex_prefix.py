# SPDX-License-Identifier: GPL-2.0-or-later
"""Opt-in local Linux engine, one immutable prefix and one child per pass."""

import hashlib
import json
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import sys
import time

if __package__:
    from .novatex_state import elapsed, sha
else:
    from novatex_state import elapsed, sha


class Retire(RuntimeError):
    """Discard the entire attempt and rebuild outside the worker."""


SETTINGS = {"TEXMFCNF", "TEXMFROOT", "TEXMFDIST", "TEXMFLOCAL", "TEXMFSYSVAR", "TEXMFSYSCONFIG",
            "TEXFORMATS", "TEXMFVAR", "TEXMFCONFIG", "TEXMFCACHE", "XDG_CACHE_HOME", "HOME"}


class Installation:
    """Trusted build_session output. Refuse stale launchers, formats or binaries."""

    def __init__(self, root):
        record = root / "session.json"
        data = record.read_bytes()
        info = json.loads(data)
        self.settings = info["inline"]["settings"]
        if (info["inline"]["protocol"] != 1 or set(self.settings) != SETTINGS
                or not all(isinstance(v, str) and v for v in self.settings.values())):
            raise ValueError("Incompatible session")
        self.launcher = str(root / "bin/candidate-lualatex")
        self.binary = info["binary"]["sha256"]
        formats = Path(self.settings["TEXFORMATS"])
        twins = formats.parent / "build.json"
        base = json.loads(twins.read_bytes())
        if base["upstream"] != info["upstream"] or not formats.is_absolute():
            raise ValueError("Inconsistent session")
        self.expected = {record: hashlib.sha256(data).hexdigest(), twins: info["baseline_sha256"],
                         root / "bin/novatex": self.binary, Path(self.launcher): info["launchers"]["candidate"],
                         formats / "lualatex.fmt": base["format_sha256"]}
        self.check()

    def check(self):
        if not all(not p.is_symlink() and p.is_file() and sha(p) == h for p, h in self.expected.items()):
            raise RuntimeError("Engine installation changed, restart the session")


def open_engine(path):
    if sys.platform != "linux":
        return None, "linux-only"
    try:
        return Installation(path.resolve(strict=True)), None
    except (OSError, ValueError, RuntimeError, TypeError, KeyError):
        return None, "session-unavailable"


def boundary(data):
    """Only called after whole-project admission. Never split a TeX input line."""
    marker = br"\begin{document}"
    if data.count(marker) != 1 or b"\r" in data.replace(b"\r\n", b""):
        return None
    match = re.search(rb"(?m)^\\begin\{document\}\r?\n", data)
    return data[:match.end()] if match else None


class Worker:
    def __init__(self, folder, entry, prefix):
        self.folder = folder
        self.entry = folder / entry.name
        self.prefix = prefix
        self.process = None
        self.pending = b""

    def close(self):
        proc, self.process = self.process, None
        if proc is None:
            return
        try:
            proc.stdin.close()
            proc.wait(timeout=0.5)
        except (OSError, subprocess.TimeoutExpired):
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
        finally:
            proc.stderr.close()

    def receive(self, kind, check):
        while True:
            check()
            if b"\n" not in self.pending:
                if len(self.pending) > 8192:
                    raise Retire("engine-protocol")
                if not select.select([self.process.stderr], [], [], 0.05)[0]:
                    continue
                block = os.read(self.process.stderr.fileno(), 4096)
                if not block:
                    raise Retire("engine-exit")
                self.pending += block
                continue
            line, self.pending = self.pending.split(b"\n", 1)
            if not line.startswith(b"NV6 "):
                continue
            if re.fullmatch(rb"NV6 fallback [a-z-]{1,48}", line):
                raise Retire(line.split()[-1].decode())
            match = re.fullmatch(b"NV6 " + kind + rb" (\d{1,12}) (\d{1,12})", line)
            if not match:
                raise Retire("engine-protocol")
            return tuple(map(int, match.groups()))

    def start(self, argv, env, check):
        # Staging happens only in the private tree. Keep the very same inode
        # between the parent's input_ln, all children and every later edit.
        data = self.entry.read_bytes()
        if not data.startswith(self.prefix):
            raise Retire("prefix-changed")
        self.entry.write_bytes(self.prefix)
        config = dict(env, NOVATEX_SESSION="inline", NOVATEX_PREFIX_JOB=self.entry.stem,
                      NOVATEX_PREFIX_BYTES=str(len(self.prefix)))
        self.process = subprocess.Popen(argv, cwd=self.folder, env=config, start_new_session=True,
                                        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.PIPE, bufsize=0)
        self.parent_kib, handles = self.receive(b"ready", check)
        self.headers = {self.entry.with_suffix(ext): self.entry.with_suffix(ext).read_bytes()
                        for ext in (".log", ".fls", ".aux")}
        local, formats = set(), set()
        for line in self.headers[self.entry.with_suffix(".fls")].decode().splitlines():
            if line.startswith("INPUT "):
                path = (self.folder / line[6:]).resolve(strict=True)
                if path.is_relative_to(self.folder):
                    local.add(path)
                elif path.suffix == ".fmt":
                    formats.add(path)
        expected = (Path(env["TEXFORMATS"]) / "lualatex.fmt").resolve(strict=True)
        if (handles != 4 or local != {self.entry, self.entry.with_suffix(".aux")}
                or formats != {expected}):
            raise Retire("prefix-inputs")
        self.entry.write_bytes(data)

    def run(self, argv, env, check, note, before):
        start = time.monotonic()
        try:
            aux = self.entry.with_suffix(".aux")
            if before != {aux.name: sha(aux)} or (self.process and self.consumed != before):
                raise Retire("aux-changed")
            if self.process is None:
                self.consumed = before
                self.start(argv, env, check)
                note.update(decision="prepare", prepare_ms=elapsed(start))
            else:
                note.update(decision="hit", prepare_ms=0)
            check()
            start = time.monotonic()
            if self.process.stdin.write(b"R") != 1:
                raise Retire("engine-pipe")
            child, faults = self.receive(b"done", check)
            note.update(resume_ms=elapsed(start), parent_kib=self.parent_kib, child_kib=child,
                        minor_faults=faults)
            if not all(p.read_bytes().startswith(v) for p, v in self.headers.items()):
                raise Retire("prefix-outputs")
        except (OSError, UnicodeError) as exc:
            raise Retire("engine-io") from exc
