# SPDX-License-Identifier: GPL-2.0-or-later
"""Linux output observations for the local corpus review only."""

from collections import Counter
from contextlib import contextmanager, ExitStack
import ctypes
import os
from pathlib import Path
import sys
import struct


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


@contextmanager
def writes(folder, row):
    """Count close-after-write operations on flat output files. OPEN separates consecutive closes."""
    lib = ctypes.CDLL(None, use_errno=True)
    fd = lib.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    require(fd >= 0, "No inotify")
    try:
        watches = {}
        for path in [folder, *(p for p in folder.rglob("*") if p.is_dir() and not p.is_symlink())]:
            wd = lib.inotify_add_watch(fd, os.fsencode(path), 0x20 | 0x08)
            require(wd >= 0 and wd not in watches, "Cannot watch output")
            watches[wd] = path.relative_to(folder)
        yield
    finally:
        counts = Counter()
        try:
            while True:
                data = os.read(fd, 65536)
                pos = 0
                while pos < len(data):
                    wd, mask, _, size = struct.unpack_from("iIII", data, pos)
                    pos += 16
                    require(not mask & 0x4000, "inotify queue overflow")
                    if mask & 0x08:
                        name = (watches[wd]/os.fsdecode(data[pos:pos+size].rstrip(b"\0"))).as_posix()
                        counts[name] += 1
                        if "write_order" in row:
                            row["write_order"].append(name)
                    pos += size
        except BlockingIOError:
            row["write_closes"] = dict(counts)
        finally:
            os.close(fd)


def inspect(app):
    """Observe the private build directory from its creation until build returns."""
    build = app["build"]
    deliveries = []

    def observe(bench, engine, root, files, entry, folder, deadline, **options):
        stage = dict(stage=folder.name)
        mkdir = Path.mkdir

        def created(path, *args, **kwargs):
            mkdir(path, *args, **kwargs)
            if path == folder:
                stack.enter_context(writes(folder, stage))
                Path.mkdir = mkdir

        # Only in this private observer process, before build starts any threads.
        with ExitStack() as stack:
            Path.mkdir = created
            try:
                result = build(bench, engine, root, files, entry, folder, deadline, **options)
            finally:
                Path.mkdir = mkdir
        ledger = folder / "audit.events"
        if ledger.is_file():
            stage["ledger"] = ledger.read_text(encoding="ascii")
        deliveries.append(stage)
        return result

    def report():
        result = deliveries.copy()
        deliveries.clear()
        return result

    app["build"] = observe
    return report


if __name__ == "__main__":
    import runpy

    require(sys.argv[1] == "--receipts", "Use only via review_general")
    runpy.run_path(str(Path(__file__).with_name("trace_preview.py")))["run"](inspect)
