# SPDX-License-Identifier: GPL-2.0-or-later
"""Local IPC for the isolated Linux session experiment. Only for trusted fixtures."""

import json
import os
from pathlib import Path
import select
import signal
import subprocess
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
                    "source_sha256": native.sha(MANAGER), "sha256": native.sha(binary)}


def elapsed(start):
    return round((time.perf_counter_ns() - start) / 1e6, 3)


class Declined(Exception):
    """Never use a PDF from the worker after this exception."""


class Session:
    def __init__(self, manager, program, folder):
        self.folder = folder
        self.args = [manager, program]
        self.process = None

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
        start = time.perf_counter_ns()
        self.process = subprocess.Popen(self.args, cwd=self.folder, env=bench.ENV,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        start_new_session=True, bufsize=0)
        row = self.event("ready", ("parent_peak_rss_kib", "open_files", "dependencies",
                                   "dependency_bytes", "manager_peak_rss_kib"))
        row["ms"] = elapsed(start)
        return row

    def replay(self):
        if self.process is None:
            raise Declined("no-worker")
        start = time.perf_counter_ns()
        try:
            self.process.stdin.write(b"run\n")
        except BrokenPipeError as exc:
            raise Declined("broken-pipe") from exc
        row = self.event("done", ("peak_rss_kib", "minor_faults", "manager_peak_rss_kib"))
        log = (self.folder / "main.log").read_text(errors="replace")
        if bench.REPEAT.search(log) or bench.BAD.search(log):
            raise Declined("diagnostic")
        row.update(aux=bench.auxiliary_state(self.folder), passes=1, ms=elapsed(start))
        row["passes_ms"] = [row["ms"]]
        return row

    def close(self):
        process, self.process = self.process, None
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
