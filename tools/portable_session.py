#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""A single-use live preamble for a fixed, trusted three-file fixture only."""

import argparse
import ctypes
import os
from pathlib import Path
import platform
import subprocess
import sys
import threading
import time

if __package__:
    from . import bench, bench_edits, bench_session as replay, build_twins as native, check_twins, publication
else:
    import bench
    import bench_edits
    import bench_session as replay
    import build_twins as native
    import check_twins
    import publication

require = check_twins.require
SWITCH = "NOVATEX_ONCE"
# Both roles run the same preamble. A four-byte message has no CR/LF ambiguity.
# Hold a real file, its offset, and a Lua global across the pause.
GATE = br"""\input{station.tex}
\begin{document}
\directlua{
  assert(novaonce == nil)
  novaonce = 17
  local f = assert(io.open("station.tex","rb"))
  local prefix = f:read(4)
  if os.getenv("NOVATEX_ONCE") == "1" then
    io.write(string.char(10) .. "NOVA_READY" .. string.char(10))
    io.flush()
    assert(io.read(4) == "next")
  end
  assert(novaonce == 17 and f:seek() == 4)
  assert(f:seek("set",0) == 0 and f:read(4) == prefix)
  assert(f:close())
}
\noindent Station \stationcode.\par"""


def project(edit="seed"):
    data = replay.original()
    data["main.tex"] = data["main.tex"].replace(br"\begin{document}", GATE)
    code = b"East" if edit == "dependency" else b"West"
    data["station.tex"] = b"\\newcommand{\\stationcode}{" + code + b"}\n"
    return replay.edit(data, "first") if edit != "seed" else data


def windows_counts(child):
    # Query our live child. Toolhelp lists threads across processes, so filter
    # by owner PID and never retain identifiers from other processes.
    from ctypes import wintypes as w
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    count = w.DWORD()
    if not api.GetProcessHandleCount(w.HANDLE(int(child._handle)), ctypes.byref(count)):
        raise ctypes.WinError(ctypes.get_last_error())
    api.CreateToolhelp32Snapshot.restype = w.HANDLE
    handle = api.CreateToolhelp32Snapshot(4, 0)  # TH32CS_SNAPTHREAD
    if handle == w.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    threads = 0
    try:
        entry = (w.DWORD * 7)()  # THREADENTRY32
        entry[0] = ctypes.sizeof(entry)
        step = api.Thread32First
        while step(w.HANDLE(handle), ctypes.byref(entry)):
            if entry[3] == child.pid:
                threads += 1
            entry[0] = ctypes.sizeof(entry)
            step = api.Thread32Next
        if ctypes.get_last_error() != 18:  # ERROR_NO_MORE_FILES
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        api.CloseHandle(w.HANDLE(handle))
    return count.value, threads


def darwin_counts(pid):
    # libproc PROC_PIDLISTFDS returns proc_fdinfo pairs. PROC_PIDTASKINFO
    # contains six 64-bit counters followed by twelve 32-bit fields.
    proc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True).proc_pidinfo
    proc.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
    descriptors = (ctypes.c_uint32 * 8192)()
    length = proc(pid, 1, 0, descriptors, ctypes.sizeof(descriptors))
    task = (ctypes.c_uint32 * 24)()
    size = proc(pid, 4, 0, task, ctypes.sizeof(task))
    require(0 < length < ctypes.sizeof(descriptors) and length % 8 == 0 and size == ctypes.sizeof(task),
            "Incomplete Darwin process evidence")
    return length // 8, task[21]


def observe(child, command, arch):
    if sys.platform == "win32":
        if __package__:
            from . import windows_process
        else:
            import windows_process
        machine = windows_process.inspect(child, Path(command[0]), arch)["machine"]
        handles, threads = windows_counts(child)
    elif sys.platform == "darwin":
        machine = platform.machine()
        binary = Path(command[0]).with_name("novatex")
        image = subprocess.check_output(["file", "-Lb", binary], text=True)
        require(machine in image, "Different Mach-O architecture")
        handles, threads = darwin_counts(child.pid)
    elif sys.platform == "linux":
        live = Path("/proc") / str(child.pid)
        require((live / "exe").samefile(Path(command[0]).with_name("novatex")), "Different ELF process")
        machine = platform.machine()
        handles = len(list((live / "fd").iterdir()))
        threads = len(list((live / "task").iterdir()))
    else:
        raise ValueError("Unsupported process observer")
    require(machine == arch and handles > 0 and threads > 0, "Incomplete live native evidence")
    return dict(machine=machine, handles=handles, threads=threads)


def dependencies(seed):
    # Retain real paths only in memory. The report contains the normalized
    # recorder manifest and aggregate counts, never host-specific directories.
    paths = set()
    for line in (seed / "main.fls").read_text(errors="replace").splitlines():
        if line.startswith("INPUT "):
            p = (seed / line[6:]).resolve()
            if p.is_file() and not p.is_relative_to(seed):
                paths.add(p)
    require(any(p.suffix == ".fmt" for p in paths) and any(p.suffix == ".cls" for p in paths),
            "Missing preamble input evidence")
    return {p: native.sha(p) for p in paths}


def invalidation(original, next_files, env, folder, deps):
    if env != bench.ENV:
        return "environment-changed"
    if original.keys() != next_files.keys():
        return "project-changed"
    if any(original[k] != next_files[k] for k in original if k != "body.tex"):
        return "dependency-changed"
    if next_files != project("first"):
        return "unreviewed-body"
    allowed = {"main.tex", "station.tex", "main.log", "main.aux", "main.fls", "main.pdf"}
    if any(p.name not in allowed or p.is_symlink() or not p.is_file() for p in folder.iterdir()):
        return "unexpected-file"
    if any(not (folder / k).is_file() or (folder / k).read_bytes() != original[k]
           for k in ("main.tex", "station.tex")):
        return "staged-input-changed"
    if any(not p.is_file() or native.sha(p) != digest for p, digest in deps.items()):
        return "runtime-changed"
    return None


def prepare(folder, engine, seed, arch, requested, row, cancel=False):
    original = project()
    replay.stage(folder, {k: v for k, v in original.items() if k != "body.tex"})
    aux = (seed / "main.aux").read_bytes()
    (folder / "main.aux").write_bytes(aux)
    env = bench.ENV.copy()
    command = engine if isinstance(engine, tuple) else (engine,)
    args = [*command, "-interaction=nonstopmode", "-file-line-error", "-halt-on-error",
            "-no-shell-escape", "--nosocket", "-recorder", "main.tex"]
    start = time.perf_counter_ns()
    deps = dependencies(seed)
    row.update(dependencies=len(deps), aux_before=bench.auxiliary_state(folder))
    with subprocess.Popen(args, cwd=folder, env={**env, SWITCH: "1"}, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as child:
        timer = threading.Timer(90, child.kill)
        timer.start()
        try:
            for line in child.stdout:
                if line.strip() == b"NOVA_READY":
                    break
            else:
                raise RuntimeError("No Lua preamble barrier")
            row.update(observe(child, command, arch))
            row["ready_ms"] = elapsed(start)
            decision = "cancelled" if cancel else invalidation(original, requested, env, folder, deps)
            if decision:
                row.update(decision="cancelled" if cancel else "fallback", reason=decision)
                return False
            resume = time.perf_counter_ns()
            (folder / "body.tex").write_bytes(requested["body.tex"])
            child.communicate(b"next", timeout=60)
            row.update(resume_ms=elapsed(resume), decision="one-use", passes=1)
            require(child.returncode == 0, "Native continuation failed")
            log = (folder / "main.log").read_text(errors="replace")
            require(not bench.BAD.search(log) and not bench.REPEAT.search(log)
                    and (folder / "main.aux").read_bytes() == aux, "Continuation needs another pass")
            row["aux"] = bench.auxiliary_state(folder)
            return True
        finally:
            timer.cancel()
            if child.poll() is None:
                child.kill()
            row["exit"] = child.wait(timeout=10)
            row["prepared_process_ms"] = row["ms"] = elapsed(start)


def elapsed(start):
    return round((time.perf_counter_ns() - start) / 1e6, 3)


def validate(pages, aux, files):
    replay.check_content(pages, aux, files)
    code = "East" if b"East" in files["station.tex"] else "West"
    require(f"Station {code}." in " ".join(pages[0]["words"]), "Stale station code")


def exercise(root, paths, record, arch):
    require(SWITCH not in bench.ENV, "Unset the experimental switch")
    root.mkdir()
    seed = root / "seed"
    replay.full(paths, seed, {}, project(), cold=True)
    pub = publication.Publication(root / "published")
    report = dict(manifests={}, cases=[], dpi=120, checkpoint="unsupported", checked=False)
    for name in ("first", "cancel", "dependency"):
        files = project(name)
        request = pub.begin(files)
        folder = root / ("worker-" + name)
        row = {}
        entry = dict(bench_edits.identify(files), case=name, builds={"session": row, "clean": {}})
        report["cases"].append(entry)
        resumed = prepare(folder, paths["candidate"], seed, arch, files, row, name == "cancel")
        print("Native preamble", name, row, flush=True)
        if name == "cancel":
            pub.cancel(request)
            require(row["decision"] == "cancelled" and row["exit"] and native.sha(pub.pdf) == saved,
                    "Cancellation changed the published PDF")
            continue
        if not resumed:
            require(name == "dependency" and row["reason"] == "dependency-changed",
                    "Unexpected session fallback")
            folder = root / "fallback"
            replay.full(paths, folder, row, files, cold=True)
            row["full_ms"] = row["ms"]
            row["ms"] = round(row["ms"] + row["prepared_process_ms"], 3)
        require(resumed == (name == "first"), "Unsafe continuation")
        clean = root / ("clean-" + name)
        replay.full(paths, clean, entry["builds"]["clean"], files, cold=True)
        evidence = {}
        for role, directory in (("clean", clean), ("session", folder)):
            item = entry["builds"][role]
            replay.inspect(directory, item, files, report, evidence.setdefault(role, []), validate=validate)
            item["status"] = "verified"
        replay.compare(entry, {**report, "build": record}, evidence, "clean", ["session"])
        pub.commit(request, entry, folder)
        saved = native.sha(pub.pdf)
        require(saved == row["pdf_sha256"], "Incorrect published revision")
    report["checked"] = True
    print("Verified single-use native preamble", arch, "hit, cancellation and full fallback. No snapshot.")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    paths, record = check_twins.verify_install(args.twins.resolve())
    out = native.destination(args.output)
    report = exercise(out / "trial", paths, record, platform.machine())
    require(check_twins.verify_install(args.twins.resolve())[1] == record, "Changed engine")
    bench.save_report(report, out / "trial.json")
