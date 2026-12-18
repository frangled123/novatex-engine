# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded Linux executor for the private, read-only-distribution review lab."""
import ctypes
from contextlib import closing
import json
import os
from pathlib import Path
import re
import select
import signal
import socket
import subprocess
import tempfile
from time import monotonic_ns as clock

if __package__:
    from . import checkpoint_guard as guard, review_texmf as study
else:
    import checkpoint_guard as guard
    import review_texmf as study

need = study.need
DYNAMIC = re.compile(rb"\\(?:directlua|latelua|lua|openout|"
                     rb"openin|write|read(?![a-z])|inputlineno|time|elapsedtime|pdfelapsedtime|"
                     rb"randomseed|uniformdeviate|normaldeviate|pdfvariable|pdffile|"
                     rb"special|immediate|catcode|scantokens|csname|everyjob|pdfextension|"
                     rb"filemoddate|filesize|filedump|mdfivesum|sys_rand|newwrite|"
                     rb"ExplSyntaxOn|primitive|endlinechar|inputencoding)|\^\^|"
                     rb"\{(?:luacode|luatexbase|filecontents)|\.(?:so|dll|dylib)\b", re.I)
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
    if any(len(data) > 16 << 20 or b"\0" in data or b"\r" in data.replace(b"\r\n", b"")
           for data in files.values()):
        return "input-layout"
    for p in folder.iterdir():
        if p.is_symlink() or not p.is_file() or p.stat().st_nlink != 1:
            return "non-private"
        if p.name not in files and (p.stem != Path(entry).stem or p.suffix not in OUTPUTS):
            return "unknown-output"
        if p.name not in files and p.suffix in (".aux", ".out", ".toc") and re.search(
                rb"\\(?:directlua|luafunction|luabytecode|latelua|openout|immediate|write[0-9])",
                p.read_bytes(), re.I):
            return "dynamic-auxiliary"
    try:
        for group in guard.scope(env):
            if isinstance(group, tuple):
                root, files_in_scope = group
                for name, _ in files_in_scope:
                    p = Path(root)/name
                    if p.suffix not in (".sty", ".tex", ".cls") or DYNAMIC.search(p.read_bytes()):
                        return "open-search-set"
    except (OSError, ValueError):
        return "open-search-set"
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
    preflight = staticmethod(eligibility)
    observe = guard.Observation
    ledger_type = Ledger

    def watch(self, folder, stem, files, entry):
        return guard.Closes(folder)

    def __init__(self, directory, stock, *, timeout=90, bodies=False):
        self.directory, self.stock, self.timeout = directory, stock, timeout
        self.bodies = bodies
        self.proc = self.channel = self.stream = None
        self.ledger = None
        self.points = []
        self.history = []
        self.reap_ns = 0
        self.observed = None
        self.previous = None
        self.serial = 0
        self.adopted = False

    def __enter__(self):
        # A cancelled fork chain may otherwise leave zombies with a container
        # init that never waits. Reap only members of our own process group.
        lib = ctypes.CDLL(None)
        previous = ctypes.c_int()
        need(lib.prctl(37, ctypes.byref(previous), 0, 0, 0) == 0, "Cannot check subreaper")
        if not previous.value:
            need(lib.prctl(36, 1, 0, 0, 0) == 0, "Cannot adopt cancelled workers")
            self.adopted = True
        return self

    def __exit__(self, *args):
        try:
            self.close()
        finally:
            if self.adopted:
                need(ctypes.CDLL(None).prctl(36, 0, 0, 0, 0) == 0, "Cannot release subreaper")
                self.adopted = False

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
                        while True:
                            try:
                                os.waitpid(-self.proc.pid, 0)
                            except ChildProcessError:
                                break
        finally:
            for handle in (self.channel, self.stream, self.ledger):
                if handle:
                    handle.close()
            self.proc = self.channel = self.stream = self.ledger = None
            self.observed = self.previous = None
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

    def full_engine(self, command, why):
        return command[0] if self.bodies and why == "no-aux" else self.stock

    def __call__(self, command, folder, env, stem, files):
        start = clock()
        self.serial += 1
        try:
            need(all((folder/name).read_bytes() == data for name, data in files.items()),
                 "Unstaged revision")
            why = self.preflight(folder, env, command[-1], files)
            if not why and self.observed:
                why = self.observed.valid(env)
                need(not select.select([self.channel], [], [], 0)[0], "Holder died between passes")
            if not why:
                try:
                    observer = self.watch(folder, stem, files, command[-1])
                except OSError:
                    why = "watch-unavailable"
            if why:
                self.close()
                token_only = self.bodies and why == "no-aux"
                engine = self.full_engine(command, why)
                cfg = dict(env, NOVATEX_TOKEN_BODIES="1") if token_only else env
                sample, raw, end = study.execute([engine, *command[1:]], folder, cfg, stem,
                                                 timeout=self.timeout)
                sample.update(reason=why, resume=0, guard=sample.get("guard", 0)+end-start-sample["ns"])
            else:
                with closing(observer) as closes:
                    if self.bodies:
                        env = dict(env, NOVATEX_TOKEN_BODIES="1")
                    sample, raw, end = self.run(command, folder, env, stem, files, start, closes)
            need(b"NovaTeX span fallback" not in raw, "Unrequested token fallback")
            for line in raw.splitlines():
                if line.startswith(b"NVSPAN "):
                    need(self.bodies and "spans" not in sample, "Unexpected token trace")
                    sample["spans"] = list(map(int, line.split()[1:]))
                if line.startswith(b"NVRUN "):
                    need(self.bodies and "runs" not in sample, "Unexpected cursor trace")
                    sample["runs"] = list(map(int, line.split()[1:]))
            need(all((folder/name).read_bytes() == data for name, data in files.items()),
                 "Source changed during pass")
            sample["serial"] = self.serial
            end = clock()
            sample["ns"] = end-start
            self.history.append(sample)
            return sample, raw, end
        except BaseException:
            self.close(abort=True)
            raise

    def run(self, command, folder, env, stem, files, start, closes):
        self.deadline = start+int(self.timeout*1e9)
        source = files[command[-1]]
        changed = None
        if self.previous is not None:
            changed = next((i for i, pair in enumerate(zip(self.previous, source)) if pair[0] != pair[1]),
                           min(len(self.previous), len(source)) if self.previous != source else None)
        old = len(self.points)
        if self.ledger is None:
            self.ledger = self.ledger_type(self.directory/"ledger.so")
        depth = self.ledger.select(folder, command, env, files)
        epoch = self.ledger.step(5)
        if not depth and self.proc:
            self.close()
            self.deadline = start+int(self.timeout*1e9)
            self.ledger = self.ledger_type(self.directory/"ledger.so")
            self.ledger.select(folder, command, env, files)
            epoch = self.ledger.step(5)
        if depth:
            self.unwind(depth)
        sample = dict(epoch=epoch, guard=clock()-start, resume=depth, saved=[],
                      invalidated=old-depth, changed_byte=changed,
                      boundary=self.points[-1] if depth else None, tail=None)
        if depth and changed is not None:
            need(self.points[-1]["pos"] <= changed, "Stale prefix")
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
            if msg[0] == "SAVE" or (msg[0] == "SEED" and hasattr(self.ledger, "seed")):
                index, pos, pages, lines, pid = map(int, msg[1:])
                initial = msg[0] == "SEED"
                if (not closes.clean() or not guard.local_inputs(folder, stem, command[-1]) or
                        (initial and not closes.initial())):
                    self.channel.sendall(b"-")
                    sample["refusal"] = "closed-writer-or-independent-read"
                    continue
                if initial:
                    need(index == 1 and not (pages or lines), "Late initialization")
                    level, reads = self.ledger.seed(pos), []
                else:
                    level, reads = self.ledger.save(folder, stem, files, command[-1], pos)
                need(index == len(self.points)+1 == level, "Wrong checkpoint depth")
                point = dict(pos=pos, pages=pages, lines=lines, reads=reads, pid=pid)
                if initial:
                    point["initial"] = True
                sample["saved"].append(point)
                self.points.append(point)
                self.channel.sendall(b"+")
            elif msg[0] == "SOURCE" and hasattr(closes, "source"):
                closes.source(*map(int, msg[1:]))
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
        else:
            before = clock()
            if self.observed is not None:
                need(not self.observed.valid(env), "Dependency changed during restore")
            try:
                self.observed = self.observe(folder, env, stem, command)
                sample.update(reads=len(self.observed.order), fonts=len(self.observed.fonts),
                              dependencies=len(self.observed.paths))
                self.previous = source
            except (OSError, ValueError):
                self.close()
                sample["retired"] = "unobservable-dependency"
            sample["guard"] += clock()-before
        end = clock()
        sample.update(ns=end-start, rss=rss)
        return sample, raw, end

    def resident(self):
        """Count proportional pages separately from the sum of shared RSS."""
        stats = {"Rss": 0, "Pss": 0, "Private_Dirty": 0}
        for point in self.points:
            path = Path("/proc")/str(point["pid"])/"smaps_rollup"
            for line in path.read_text().splitlines():
                name, _, value = line.partition(":")
                if name in stats:
                    stats[name] += int(value.split()[0])
        return stats
