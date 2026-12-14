# SPDX-License-Identifier: GPL-2.0-or-later
"""Local IPC for the isolated Linux session experiment. Only for trusted fixtures."""

import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import time

if __package__:
    from . import bench, build_profile, build_session, build_twins as native, check_twins
else:
    import bench
    import build_profile
    import build_session
    import build_twins as native
    import check_twins

FIXTURE = native.ROOT / "benchmarks/session"
MANAGER = native.ROOT / "engine/session.rs"


def engines(twins, variant):
    launchers, baseline = check_twins.verify_install(twins)
    record = json.loads((variant / "session.json").read_text())
    series = build_profile.patch_series(build_session.PATCH, build_session.FILES)
    binary = variant / "bin/novatex"
    wrapper = variant / "bin/candidate-lualatex"
    if (record["baseline_sha256"] != native.sha(twins / "build.json")
            or record["patches"] != series or record["upstream"] != baseline["upstream"]
            or binary.is_symlink() or native.sha(binary) != record["binary"]["sha256"]
            or native.sha(variant / "candidate/texk/web2c/luahbtex") != native.sha(binary)
            or native.sha(binary) == baseline["binaries"]["reference"]["sha256"]
            or native.sha(wrapper) != record["launchers"]["candidate"]):
        raise ValueError("Rebuild the session experiment for this baseline and patch")
    return {"reference": launchers["reference"], "candidate": str(wrapper)}, baseline, record


def build_manager(out):
    binary = out / "manager"
    flags = ["--edition=2021", "-O", "-C", "strip=symbols"]
    rustc = bench.executable("rustc")
    subprocess.run([rustc, *flags, MANAGER, "-o", binary], check=True, timeout=120)
    return binary, {"version": subprocess.check_output([rustc, "--version"], text=True).strip(),
                    "compiler_sha256": native.sha(Path(rustc)), "flags": flags,
                    "source_sha256": native.sha(MANAGER), "chapters_sha256": native.sha(MANAGER.with_name("chapters.rs")),
                    "sha256": native.sha(binary)}


def elapsed(start):
    return round((time.perf_counter_ns() - start) / 1e6, 3)


class Declined(Exception):
    """Never use a PDF from the worker after this exception."""


def require_worker(manager):
    if sys.platform != "linux":
        raise Declined("linux-only")
    if not all(Path("/proc/self", name).is_dir() for name in ("fd", "task")):
        raise Declined("missing-procfs")
    if manager is None:
        raise Declined("manager-unavailable")


class Session:
    def __init__(self, manager, program, folder, *, project=None, history=False, field=None, chapters=False):
        self.folder = folder
        self.project = project
        self.args = [manager, program]
        self.history = history
        if chapters:
            if field is not None or history:
                raise ValueError("Mixed session modes")
            self.args.append("--chapters")
        if field is not None:
            if history or field not in {"cjk", "plot"}:
                raise ValueError("Unknown or mixed session modes")
            self.args.append("--field-" + field)
        if history:
            self.args.append("--history")
        self.process = None
        self.inflight = False

    def event(self, name, keys):
        fd = self.process.stdout.fileno()
        deadline = time.monotonic() + 120
        data = b""
        while not data.endswith(b"\n"):
            if not select.select([fd], [], [], max(0, deadline - time.monotonic()))[0]:
                raise Declined("timeout")
            chunk = os.read(fd, 1024)
            if not chunk or len(data) + len(chunk) > 1024:
                raise Declined("worker-exit")
            data += chunk
        fields = data.decode("ascii", "replace").split()
        if len(fields) == 2 and fields[0] == "fallback":
            raise Declined(fields[1])
        if (len(fields) != 1 + len(keys) or fields[0] != name
                or not all(s.isdecimal() for s in fields[1:])):
            raise Declined("protocol")
        return dict(zip(keys, map(int, fields[1:])))

    def start(self):
        require_worker(self.args[0])
        if self.process is not None:
            raise Declined("already-started")
        start = time.perf_counter_ns()
        self.environment = bench.ENV.copy()
        self.process = subprocess.Popen(self.args, cwd=self.folder, env=self.environment,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        start_new_session=True, bufsize=0)
        keys = ("parent_peak_rss_kib", "open_files", "dependencies",
                "dependency_bytes", "manager_peak_rss_kib")
        if self.history:
            keys += ("prefix_pages", "prefix_pdf_bytes")
        row = self.event("ready", keys)
        row["ms"] = elapsed(start)
        return row

    def submit(self):
        require_worker(self.args[0])
        if self.process is None:
            raise Declined("no-worker")
        if self.inflight:
            raise Declined("busy")
        if self.environment != bench.ENV:
            raise Declined("environment-changed")
        self.inflight = True
        try:
            self.process.stdin.write(b"run\n")
        except BrokenPipeError as exc:
            raise Declined("broken-pipe") from exc

    def replay(self):
        start = time.perf_counter_ns()
        self.submit()
        row = self.event("done", ("peak_rss_kib", "minor_faults", "manager_peak_rss_kib"))
        if self.environment != bench.ENV:
            raise Declined("environment-changed")
        log = (self.folder / "main.log").read_text(errors="replace")
        if bench.REPEAT.search(log) or bench.BAD.search(log):
            raise Declined("diagnostic")
        row.update(aux=bench.auxiliary_state(self.folder), passes=1, ms=elapsed(start))
        row["passes_ms"] = [row["ms"]]
        self.inflight = False
        return row

    def close(self):
        process, self.process = self.process, None
        self.inflight = False
        if process is None:
            return
        process.stdin.close()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            # This group contains just this manager, its parent engine and child.
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)
        finally:
            process.stdout.close()
