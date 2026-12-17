# SPDX-License-Identifier: GPL-2.0-or-later
"""Linux-only simultaneous rollups for the specific processes started by the edit driver."""

from functools import partial
import os
from pathlib import Path
import select
import struct
import subprocess
import sys
import time
from unittest.mock import patch

if __package__:
    from . import live_rss
else:
    import live_rss

FIELDS = ("rss", "pss", "private")


def rollup(lines):
    values = {s.split(":")[0]: int(s.split()[1]) for s in lines if s.startswith(
        ("Rss:", "Pss:", "Private_Clean:", "Private_Dirty:", "Private_Hugetlb:"))}
    return dict(rss=values["Rss"], pss=values["Pss"],
                private=values["Private_Clean"]+values["Private_Dirty"]+values.get("Private_Hugetlb", 0))


def identity(folder):
    fields = (folder / "stat").read_text().rsplit(")", 1)[1].split()
    return int(fields[1]), int(fields[19])  # parent and process start tick


class Memory:
    """All role totals in a sample come from one sweep. Never sum independent peaks."""
    def __init__(self, binary):
        self.binary = binary
        self.samples = []
        self.seen = {}
        self.start = time.perf_counter_ns()

    def sample(self, process):
        self.sweep(process.pid, "cli")

    def sweep(self, pid, root):
        start = time.perf_counter_ns()
        point = dict(us=(start-self.start)//1000, roles={}, missing=False)
        try:
            links = live_rss.parents()
            queue = [(pid, None, root)]
            while queue:
                item, expected, role = queue.pop()
                folder = Path("/proc") / str(item)
                before = identity(folder)
                if expected is not None and before[0] != expected:
                    raise ValueError("Child changed")
                if role == "other" and (folder / "exe").samefile(self.binary):
                    role = "engine" if expected == pid else "child"
                values = rollup((folder / "smaps_rollup").read_text().splitlines())
                if before != identity(folder):
                    raise ValueError("Process changed")
                self.seen[item] = before[1]
                group = point["roles"].setdefault(role, dict.fromkeys(FIELDS, 0))
                for key in FIELDS:
                    group[key] += values[key]
                queue.extend((child, item, "other") for child in links.get(item, ()))
            point["sum"] = {k: sum(v[k] for v in point["roles"].values()) for k in FIELDS}
        except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError):
            point["missing"] = True
        point["cost_us"] = (time.perf_counter_ns()-start)//1000
        self.samples.append(point)

    def released(self):
        try:
            for pid, start in self.seen.items():
                try:
                    if identity(Path("/proc") / str(pid))[1] == start:
                        return False
                except FileNotFoundError:
                    continue
        except (OSError, IndexError, ValueError):
            return None
        return True if self.seen else None

    def report(self):
        good = [p for p in self.samples if not p["missing"]]
        peaks = {k: max((p["sum"][k] for p in good), default=None) for k in FIELDS}
        return dict(samples=self.samples, missing=len(self.samples)-len(good), peaks_kib=peaks,
                    sampled_max_rss_sum_kib=peaks["rss"], sweep_us=sum(p["cost_us"] for p in self.samples))


def retained(pool, ed, engine, folder, files, monitor):
    """Use the existing engine-launch notification pipe, excluding the measurement driver."""
    if sys.platform != "linux":
        raise RuntimeError("Linux rollups only")
    rd, wr = os.pipe()
    try:
        launch = partial(ed.bench.measurements.timed_process, pid_fd=wr)
        with patch.object(ed.bench.measurements, "timed_process", launch):
            job = pool.submit(ed.original, engine, folder, files)
            pid = None
            while not job.done():
                if select.select([rd], [], [], .05)[0]:
                    child, = struct.unpack("<i", os.read(rd, 4))
                    pid = child if child > 0 else None
                if pid:
                    monitor.sweep(pid, "engine")
            return job.result()
    finally:
        os.close(rd)
        os.close(wr)
