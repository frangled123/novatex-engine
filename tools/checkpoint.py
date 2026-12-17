# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded Linux executor for the private, read-only-distribution review lab."""
import ctypes
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import tempfile
from time import monotonic_ns as clock

if __package__:
    from . import review_texmf as study
else:
    import review_texmf as study

need = study.need
DYNAMIC = re.compile(rb"\\(?:directlua|latelua|lua(?:exec|function|call|bytecode)|openout|"
                     rb"openin|write|read(?![a-z])|inputlineno|time|elapsedtime|pdfelapsedtime|"
                     rb"randomseed|uniformdeviate|normaldeviate|pdfvariable|pdffile|"
                     rb"special|immediate|catcode|scantokens|csname|everyjob)|\^\^", re.I)
OUTPUTS = (".log", ".pdf", ".fls", ".aux", ".toc", ".out")


def eligibility(folder, env, entry, files):
    """Conservative preflight for reviewed sources only, not a TeX sandbox."""
    if env.get("FORCE_SOURCE_DATE") != "1" or not env.get("SOURCE_DATE_EPOCH"):
        return "clock"
    if not (folder/(Path(entry).stem+".aux")).is_file():
        return "no-aux"
    if any(Path(name).name != name or not name.endswith(".tex") for name in files):
        return "open-input-set"
    if any(DYNAMIC.search(data) for data in files.values()):
        return "dynamic"
    for p in folder.iterdir():
        if p.is_symlink() or not p.is_file() or p.stat().st_nlink != 1:
            return "non-private"
        if p.name not in files and (p.stem != Path(entry).stem or p.suffix not in OUTPUTS):
            return "unknown-output"
    return None


class Ledger:
    def __init__(self, library):
        self.lib = ctypes.CDLL(str(library))
        handle, count, data = ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p
        self.lib.cp_create.restype = handle
        self.lib.cp_drop.argtypes = [handle]
        self.lib.cp_drop.restype = None
        self.lib.cp_step.argtypes = [handle, ctypes.c_uint32, data, count, data, count, count]
        self.lib.cp_step.restype = ctypes.c_int64
        self.ptr = self.lib.cp_create()

    def step(self, op, name=b"", value=b"", offset=0):
        result = self.lib.cp_step(self.ptr, op, name, len(name), value, len(value), offset)
        need(result >= 0, "Rejected checkpoint generation")
        return result

    def select(self, folder, command, env, files):
        entry = command[-1]
        auxiliary = study.g.auxiliary(folder)
        context = json.dumps([str(folder), folder.stat().st_ino, list(map(str, command)),
                              env, auxiliary], sort_keys=True).encode()
        self.step(0, context, files[entry])
        for name, data in files.items():
            if name != entry:
                self.step(1, os.fsencode(name), data)
        return self.step(2)

    def save(self, folder, stem, files, entry, offset):
        fls = (folder/(stem+".fls")).read_text().splitlines()
        local = {Path(os.path.abspath(folder/line[6:])) for line in fls if line.startswith("INPUT ")}
        reads = sorted(name for name in files if name != entry and folder/name in local)
        for name in reads:
            self.step(3, os.fsencode(name))
        return self.step(4, offset=offset), reads

    def close(self):
        self.lib.cp_drop(self.ptr)
        self.ptr = None


class Executor:
    """One linear stack of COW parents for one isolated workspace."""
    def __init__(self, directory, stock, *, timeout=90):
        self.directory, self.stock, self.timeout = directory, stock, timeout
        self.proc = self.channel = self.stream = None
        self.ledger = None
        self.points = []
        self.history = []
        self.reap_ns = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def receive(self):
        remaining = self.deadline-clock()
        if remaining <= 0:
            raise TimeoutError("Checkpoint deadline")
        self.channel.settimeout(remaining/1e9)
        return self.channel.recv(512).decode("ascii").split()

    def unwind(self, depth):
        while len(self.points) > depth:
            self.channel.sendall(b"P")
            need(self.receive() == ["READY"], "Lost checkpoint parent")
            self.points.pop()

    def close(self, abort=False):
        start = clock()
        try:
            if self.proc and self.proc.returncode is None:
                try:
                    if not abort and self.points:
                        self.deadline = clock()+2_000_000_000
                        self.unwind(1)
                        self.channel.sendall(b"Q")
                        self.proc.wait(timeout=2)
                finally:
                    if self.proc.returncode is None:
                        try:
                            os.killpg(self.proc.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        self.proc.wait(timeout=5)
        finally:
            for handle in (self.channel, self.stream, self.ledger):
                if handle:
                    handle.close()
            self.proc = self.channel = self.stream = self.ledger = None
            self.points.clear()
            self.reap_ns += clock()-start

    def launch(self, command, folder, env):
        self.stream = tempfile.TemporaryFile(dir=env["TMPDIR"])
        self.channel, other = socket.socketpair(type=socket.SOCK_SEQPACKET)
        with other:
            cfg = dict(env, NOVATEX_CHECKPOINT_FD=str(other.fileno()),
                       NOVATEX_CHECKPOINT_ENTRY=command[-1])
            self.proc = subprocess.Popen(command, cwd=folder, env=cfg, stdin=subprocess.DEVNULL,
                                         stdout=self.stream, stderr=subprocess.STDOUT,
                                         pass_fds=(other.fileno(),), start_new_session=True)

    def __call__(self, command, folder, env, stem, files):
        start = clock()
        try:
            why = eligibility(folder, env, command[-1], files)
            if why:
                self.close()
                sample, raw, end = study.execute([self.stock, *command[1:]], folder, env, stem)
                sample.update(reason=why, resume=0, guard=sample.get("guard", 0)+end-start-sample["ns"])
            else:
                sample, raw, end = self.run(command, folder, env, stem, files, start)
            self.history.append(sample)
            return sample, raw, end
        except BaseException:
            self.close(abort=True)
            raise

    def run(self, command, folder, env, stem, files, start):
        self.deadline = start+int(self.timeout*1e9)
        if self.ledger is None:
            self.ledger = Ledger(self.directory/"ledger.so")
        depth = self.ledger.select(folder, command, env, files)
        epoch = self.ledger.step(5)
        if not depth and self.proc:
            self.close()
            self.deadline = start+int(self.timeout*1e9)
            self.ledger = Ledger(self.directory/"ledger.so")
            self.ledger.select(folder, command, env, files)
            epoch = self.ledger.step(5)
        if depth:
            self.unwind(depth)
        sample = dict(epoch=epoch, guard=clock()-start, resume=depth, saved=[],
                      boundary=self.points[-1] if depth else None, tail=None)
        if depth:
            self.channel.sendall(b"R")
        else:
            self.launch(command, folder, env)
        while True:
            msg = self.receive()
            if not msg:
                need(not self.points, "Unexpected end of checkpoint stack")
                _, status, usage = os.wait4(self.proc.pid, 0)
                self.proc.returncode = os.waitstatus_to_exitcode(status)
                rss = usage.ru_maxrss
                break
            if msg[0] == "SAVE":
                index, pos, pages, lines, pid = map(int, msg[1:])
                level, reads = self.ledger.save(folder, stem, files, command[-1], pos)
                need(index == len(self.points)+1 == level, "Wrong checkpoint depth")
                point = dict(pos=pos, pages=pages, lines=lines, reads=reads, pid=pid)
                sample["saved"].append(point)
                self.points.append(point)
                self.channel.sendall(b"+")
            elif msg[0] == "EXEC":
                sample["execution"] = list(map(int, msg[1:]))
            elif msg[0] == "DONE":
                status, rss, faults = map(int, msg[1:])
                sample.update(faults=faults)
                break
            else:
                raise RuntimeError("Invalid checkpoint event")
        self.stream.seek(0)
        raw = self.stream.read()
        if status:
            raise RuntimeError(f"Worker {status}: "+raw[-1200:].decode(errors="replace"))
        if not self.points:
            self.close()
            sample["reason"] = "no-boundary"
        end = clock()
        sample.update(ns=end-start, rss=rss)
        return sample, raw, end
