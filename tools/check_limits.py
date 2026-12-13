# SPDX-License-Identifier: GPL-2.0-or-later
"""Additional native qualification for trusted fixtures on each runner."""

import os
import subprocess
import time
import unicodedata

if __package__:
    from . import bench, bench_edits, bench_session as replay, publication
else:
    import bench
    import bench_edits
    import bench_session as replay
    import publication

ARGS = ["-interaction=nonstopmode", "-halt-on-error", "-file-line-error", "-no-shell-escape",
        "--nosocket", "-recorder", "main.tex"]
# The parent deliberately keeps stdin open. Wait in Lua without polling the CPU.
PAUSE = br"""\directlua{
  local f = assert(io.open("ready", "wb"))
  assert(f:write("waiting"))
  assert(f:close())
  io.stdin:read("*l")
}
"""


def filesystem(folder):
    folder.mkdir()
    name = "Café 岸.tex"
    target = folder / name
    target.write_bytes(b"first")
    case = (folder / name.lower()).exists()
    equivalent = (folder / unicodedata.normalize("NFD", name)).exists()
    replacement = folder / "new"
    replacement.write_bytes(b"next")
    os.replace(replacement, target)
    if target.read_bytes() != b"next" or replacement.exists() or len(list(folder.iterdir())) != 1:
        raise RuntimeError("Failed Unicode path replacement")
    return dict(case_alias=case, normalization_alias=equivalent, replace=True)


def cancel(folder, engine, timeout=60):
    start = time.monotonic()
    marker = folder / "ready"
    if marker.exists():
        raise RuntimeError("Stale cancellation marker")
    with subprocess.Popen([engine, *ARGS], cwd=folder, env=bench.ENV, stdin=subprocess.PIPE,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as child:
        try:
            while not marker.exists() or marker.read_bytes() != b"waiting":
                if time.monotonic() - start > timeout or child.poll() is not None:
                    raise RuntimeError("TeX did not reach the cancellation point")
                time.sleep(.01)
            if child.poll() is not None:
                raise RuntimeError("TeX exited before cancellation")
            requested = time.monotonic()
            child.terminate()
            status = child.wait(timeout=10)
            finished = time.monotonic()
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=10)
    if status == 0 or (folder / "main.pdf").exists():
        raise RuntimeError("Cancelled TeX unexpectedly completed")
    marker.unlink()
    return dict(exit=status, started_ms=round(1000 * (requested - start), 3),
                cancel_ms=round(1000 * (finished - requested), 3))


def small_buffer(folder, engine):
    samples = []
    result = bench.measurements.timed_process([engine, "--cnf-line=buf_size=4096", *ARGS],
                                              folder, bench.ENV, samples)
    log = result.stdout + result.stderr
    if (result.returncode != 1 or b"bufsize=4096" not in log or
            (folder / "main.pdf").exists() or not (folder / "main.aux").exists()):
        raise RuntimeError("Missing input buffer failure or unexpected PDF")
    return dict(exit=result.returncode, buffer=4096, process=samples[0], aux=bench.auxiliary_state(folder))


def reject(publisher, request, folder, saved):
    publisher.cancel(request)
    try:
        publisher.commit(request, {}, folder)
    except publication.Refused as exc:
        if str(exc) != "superseded":
            raise
    else:
        raise RuntimeError("Accepted a late result")
    if publisher.pdf.read_bytes() != saved:
        raise RuntimeError("Unverified revision replaced the published PDF")


def exercise(root, report, engine, publisher, verify):
    result = report["limits"] = {"filesystem": filesystem(root / "file probe")}
    saved = publisher.pdf.read_bytes()
    folder = root / "interrupted project"
    sources = replay.edit(replay.original(), "preamble")
    pending = {**sources, "body.tex": PAUSE + sources["body.tex"]}
    replay.stage(folder, pending)
    request = publisher.begin(pending)
    result["interrupted"] = dict(cancel(folder, engine), **bench_edits.identify(pending))
    reject(publisher, request, folder, saved)

    # Keep incomplete auxiliary files on disk. Rebuild these exact bytes after
    # removing only the command-line memory limit.
    sources["body.tex"] = b"%" + b"x" * 8192 + b"\n" + sources["body.tex"]
    replay.stage(folder, sources)
    request = publisher.begin(sources)
    result["limited"] = dict(small_buffer(folder, engine), **bench_edits.identify(sources))
    reject(publisher, request, folder, saved)
    request = publisher.begin(sources)
    rows = {"session": {}, "clean": {}}
    entry = result["recovery"] = dict(bench_edits.identify(sources), builds=rows)
    clean = root / "clean recovery"
    paths = {"reference": engine}
    replay.full(paths, folder, rows["session"], sources)
    replay.full(paths, clean, rows["clean"], sources, cold=True)
    verify(entry, clean, folder, sources, report)
    publisher.commit(request, entry, folder)
    if publisher.pdf.read_bytes() == saved or publisher.pdf.read_bytes() != (folder / "main.pdf").read_bytes():
        raise RuntimeError("Wrong recovered PDF")
    result["source_bytes"] = sum(map(len, sources.values()))
    result["project_bytes"] = sum(path.stat().st_size for path in folder.iterdir())
    print("Native limits", result["filesystem"], "cancel", result["interrupted"]["cancel_ms"],
          "ms buffer", result["limited"]["buffer"], "recovered", rows["session"]["passes"],
          "passes", rows["session"]["ms"], "ms", rows["session"]["peak_rss_kib"],
          "KiB source", result["source_bytes"], "project", result["project_bytes"], "bytes", flush=True)
