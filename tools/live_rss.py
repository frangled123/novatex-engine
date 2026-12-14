# SPDX-License-Identifier: GPL-2.0-or-later
"""Optional RSS observations of a process we launched and its live descendants."""

from pathlib import Path
import subprocess
import sys
import time


def status(pid):
    text = (Path("/proc") / str(pid) / "status").read_text(errors="replace")
    values = {line.split(":", 1)[0]: int(line.split()[1]) for line in text.splitlines()
              if line.startswith(("PPid:", "VmRSS:", "VmHWM:"))}
    return values["PPid"], values["VmRSS"], values["VmHWM"]


def children(pid):
    # A browser may spawn a renderer from a thread other than its main thread.
    result = set()
    paths = list((Path("/proc") / str(pid) / "task").glob("*/children"))
    if not paths:
        return None
    for path in paths:
        try:
            result.update(map(int, path.read_text().split()))
        except OSError:
            return None
    return result


def parents():
    # CONFIG_CHECKPOINT_RESTORE is optional. On kernels without children
    # files, request only numeric PID relationships, never process arguments.
    pairs = subprocess.check_output(["ps", "-e", "-o", "pid=", "-o", "ppid="], timeout=3, text=True)
    links = {}
    for line in pairs.splitlines():
        child, parent = map(int, line.split())
        links.setdefault(parent, []).append(child)
    return links


def tree(pid):
    if sys.platform != "linux":
        return dict(status="unsupported")
    queue = [(pid, None)]
    seen = set()
    rss = 0
    rows = []
    partial = False
    links = None
    while queue:
        item, expected = queue.pop()
        if item in seen:
            continue
        seen.add(item)
        try:
            parent, current, peak = status(item)
            if expected is not None and parent != expected:
                partial = True
                continue
            rss += current
            rows.append(dict(depth_root=item == pid, rss_kib=current, hwm_kib=peak))
            children_here = children(item) if links is None else None
            if children_here is None:
                if links is None:
                    links = parents()
                children_here = links.get(item, [])
            queue.extend((child, item) for child in children_here)
        except (KeyError, ValueError, OSError, subprocess.SubprocessError):
            partial = True
    if not rows or not rows[0]["depth_root"]:
        return dict(status="unavailable")
    return dict(status="partial" if partial else "observed", processes=len(rows),
                enumeration="ps" if links is not None else "procfs",
                rss_sum_kib=rss, root=rows[0], descendants=rows[1:])


class Monitor:
    """Sampled summed RSS includes shared pages. Never treat it as exclusive RAM."""
    def __init__(self):
        self.start = time.monotonic()
        self.observations = []

    def sample(self, process):
        row = tree(process.pid)
        self.observations.append(dict(ms=round((time.monotonic() - self.start)*1000, 3),
                                      enumeration=row.get("enumeration"),
                                      status=row["status"], processes=row.get("processes"),
                                      rss_sum_kib=row.get("rss_sum_kib")))

    def report(self):
        values = [row["rss_sum_kib"] for row in self.observations if row["rss_sum_kib"] is not None]
        return dict(samples=self.observations, sampled_max_rss_sum_kib=max(values, default=None),
                    scope="sampled live tree RSS, shared pages counted repeatedly, not an allocation limit")
