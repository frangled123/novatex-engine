# SPDX-License-Identifier: GPL-2.0-or-later
"""Atomic PDF replacement in a private test directory, with one cooperating writer."""

from dataclasses import dataclass, field
import os
from pathlib import Path
import tempfile
import threading
import time

if __package__:
    from . import bench, bench_edits
else:
    import bench
    import bench_edits


@dataclass(frozen=True, eq=False)
class Request:
    number: int
    revision: str
    deadline_ns: int | None = None


@dataclass(frozen=True)
class Preview:
    request: Request
    pdf: bytes
    status: str = field(default="unverified", init=False)


class Refused(RuntimeError):
    pass


class Publication:
    def __init__(self, directory):
        directory.mkdir()
        self.pdf = directory / "main.pdf"
        self.lock = threading.Lock()
        self.active = None
        self.serial = 0

    def begin(self, sources, *, deadline_ns=None):
        with self.lock:
            self.serial += 1
            self.environment = bench.ENV.copy()
            self.active = Request(self.serial, bench_edits.identify(sources)["revision"], deadline_ns)
            return self.active

    def cancel(self, request):
        with self.lock:
            if self.active is request:
                self.active = None

    def require_current(self, request):
        if self.active is not request:
            raise Refused("superseded")
        if request.deadline_ns is not None and time.perf_counter_ns() >= request.deadline_ns:
            raise Refused("timeout")
        if bench.ENV != self.environment:
            raise Refused("environment-changed")

    def current(self, request):
        with self.lock:
            self.require_current(request)

    def commit(self, request, entry, folder, *, validate=None):
        """Only accept the exact inspected bytes of the current successful pair."""
        with self.lock:
            self.require_current(request)
        builds = entry["builds"]
        candidate, reference = builds["session"], builds["clean"]
        if (entry.get("differences") != {} or entry["revision"] != request.revision
                or any(r.get("status") != "verified" for r in (candidate, reference))
                or candidate["manifest_sha256"] != reference["manifest_sha256"]
                or bench.differences(reference, candidate)):
            raise Refused("unverified")
        data = (folder / "main.pdf").read_bytes()
        if bench.sha(data) != candidate["pdf_sha256"]:
            raise Refused("pdf-changed")
        with tempfile.TemporaryDirectory(dir=self.pdf.parent) as tmp:
            temporary = Path(tmp) / "next.pdf"
            with temporary.open("xb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            if validate is not None:
                validate()
            if temporary.is_symlink() or temporary.read_bytes() != data:
                raise Refused("temporary-changed")
            with self.lock:
                self.require_current(request)
                current = {name: (folder / name).read_bytes() for name in entry["source_sha256"]}
                allowed = set(current) | {"main.log", "main.fls", "main.aux", "main.pdf"}
                if ".toc" in candidate["aux"]:
                    allowed.add("main.toc")
                if "events" in candidate or "events" in reference:
                    receipt = folder / "main.events"
                    if (candidate.get("events") != reference.get("events") or not receipt.is_file()
                            or receipt.is_symlink() or not isinstance(candidate.get("events"), str)
                            or receipt.read_bytes() != candidate["events"].encode("ascii")):
                        raise Refused("events-changed")
                    allowed.add("main.events")
                if (any(p.name not in allowed or p.is_symlink() for p in folder.iterdir())
                        or bench_edits.identify(current)["revision"] != request.revision
                        or bench.auxiliary_state(folder) != candidate["aux"]
                        or bench.measurements.digest(bench.measurements.tex_inputs(folder))
                        != candidate["manifest_sha256"]):
                    raise Refused("inputs-changed")
                self.require_current(request)
                os.replace(temporary, self.pdf)
                self.active = None
