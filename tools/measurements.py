# SPDX-License-Identifier: GPL-2.0-or-later
"""Host, input provenance, child resource usage and paired observations."""

from collections import defaultdict
from contextvars import ContextVar
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import re
import signal
import statistics
import subprocess
import sys
import time


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(value):
    return sha(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


KINDS = {
    "format": {".fmt"},
    "macro": {".tex", ".cls", ".clo", ".sty", ".def", ".cfg", ".ldf", ".fd", ".lua", ".lbx"},
    "font": {".otf", ".ttf", ".ttc", ".pfb", ".tfm", ".vf", ".enc", ".map"},
    "bibliography": {".bib", ".bst"},
}


def logical_source(path, project):
    """Separate source identity from bytes. Never hash a machine's installation prefix."""
    if path.is_relative_to(project):
        return "project", path.relative_to(project).as_posix()
    for i, part in enumerate(path.parts):
        if part in {"texmf", "texmf-dist", "texmf-local", "texmf-var", "web2c"}:
            return "texmf", "/".join(path.parts[i:])
    return "external", path.name


def tex_inputs(folder, *, jobname="main", all_recorded=False):
    """Catalog files independently of read order. Repeated reads retain their positions."""
    folder = Path(os.path.abspath(folder))
    recorder = (folder / (jobname + ".fls")).read_text(errors="replace")
    log = (folder / (jobname + ".log")).read_text(errors="replace").replace("\n", "")
    groups = defaultdict(set)
    kinds = {}

    def record(names):
        paths = []
        for name in names:
            path = Path(os.path.abspath(folder / name))
            kind = next((k for k, exts in KINDS.items() if path.suffix.lower() in exts), None)
            if (kind or all_recorded) and path.is_file():
                groups[logical_source(path, folder)].add(path)
                kinds[path] = kind or "resource"
                paths.append(path)
        return paths

    reads = record(line[6:] for line in recorder.splitlines() if line.startswith("INPUT "))
    fonts = record(re.findall(r"<([^<>]+\.(?:otf|ttf|ttc|pfb))>", log))
    # BibTeX has a separate resolver. The public fixture uses exactly this database and style.
    if not all_recorded and (folder / "sources.bib").exists():
        style = subprocess.check_output(["kpsewhich", "plain.bst"], cwd=folder,
                                        text=True, timeout=10).strip()
        record(["sources.bib", style])

    files, indices = [], {}
    for (scope, relative), paths in sorted(groups.items()):
        # Identical logical paths in different external trees get distinct stable slots.
        # Absolute paths are used locally for sorting only.
        for slot, path in enumerate(sorted(paths)):
            indices[path] = len(files)
            files.append({"name": path.name, "kind": kinds[path], "scope": scope,
                          "source_id": digest([scope, relative, slot]),
                          "sha256": sha(path.read_bytes())})
    return {"files": files, "recorder_order": [indices[p] for p in reads],
            "log_fonts": [indices[p] for p in fonts]}


def register_inputs(folder, manifests):
    manifest = tex_inputs(folder)
    key = digest(manifest)
    manifests.setdefault(key, manifest)
    return key


def host():
    """Allowlisted facts only. Exclude hostname, login, environment and search paths."""
    facts = {"python": platform.python_version(), "logical_cpus": os.cpu_count(),
             "kernel": re.match(r"[\d.]*", platform.release())[0]}
    if hasattr(os, "sysconf") and "SC_PHYS_PAGES" in os.sysconf_names:
        facts["physical_bytes"] = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    if sys.platform == "linux":
        if Path("/proc/cpuinfo").exists():
            info = Path("/proc/cpuinfo").read_text(errors="replace")
            model = re.search(r"(?m)^model name\s*:\s*(.+)$", info)
            if model:
                facts["cpu"] = model[1]
        for key, filename in (("memory_limit_bytes", "memory.max"), ("cpu_quota", "cpu.max")):
            path = Path("/sys/fs/cgroup", filename)
            if path.is_file():
                facts[key] = path.read_text().strip()
    if sys.platform == "darwin":
        facts["macos"] = platform.mac_ver()[0]
    return facts


LAUNCHER = Path(__file__).with_name("child_rss.py").resolve()
POSIX_RSS = (hasattr(os, "wait4") and hasattr(os, "posix_spawn")
             and sys.platform in {"linux", "darwin"})
WINDOWS_RSS = sys.platform == "win32" and sys.implementation.name == "cpython"
WINDOWS_OBSERVER = ContextVar("windows_engine_observer", default=None)
RSS_SUPPORTED = POSIX_RSS or WINDOWS_RSS
RSS_SCOPE = ("child PeakWorkingSetSize in KiB" if WINDOWS_RSS else
             "max child ru_maxrss in KiB" if POSIX_RSS else "unavailable")


def windows_peak_kib(child):
    """Read the specific child's peak while CPython still owns the process handle."""
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD),
                    ("peak", ctypes.c_size_t), ("rest", ctypes.c_size_t * 7)]

    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    query = ctypes.WinDLL("kernel32", use_last_error=True).K32GetProcessMemoryInfo
    query.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    query.restype = wintypes.BOOL
    if not query(int(child._handle), ctypes.byref(counters), counters.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    if not counters.peak:
        raise RuntimeError("Empty PeakWorkingSetSize")
    return math.ceil(counters.peak / 1024)

PROFILE_PREFIX = b"NOVATEX_PROFILE_V1 "
PROFILE_FUNCTIONS = ("lua_initialize", "load_fmt_file", "main_control", "start_input",
                     "tex_def_font", "macro_call", "luacall", "luafunctioncall",
                     "do_run_callback", "line_break", "ship_out", "wrapup_backend", "luatokencall")


def parse_profile(output):
    """Accept only a complete native record and mutually consistent exclusive times."""
    if PROFILE_PREFIX not in output:
        return None
    records = [line[len(PROFILE_PREFIX):] for line in output.splitlines()
               if line.startswith(PROFILE_PREFIX)]
    try:
        record, = records
        data = json.loads(record)
        total = data["elapsed_ns"]
        document, paragraph = data["document_ns"], data["first_paragraph_ns"]
        functions = data["functions"]
        if (set(data) != {"valid", "elapsed_ns", "document_ns", "first_paragraph_ns", "functions"}
                or data["valid"] is not True or set(functions) != set(PROFILE_FUNCTIONS)
                or any(type(x) is not int for x in (total, document, paragraph))
                or not 0 <= document <= total or paragraph and not document <= paragraph <= total):
            raise ValueError
        for row in functions.values():
            if (set(row) != {"calls", "first_ns", "last_ns", "inclusive_ns", "self_ns"}
                    or any(type(x) is not int or x < 0 for x in row.values())
                    or not row["first_ns"] <= row["last_ns"] <= total
                    or row["self_ns"] > row["inclusive_ns"]
                    or not row["calls"] and any(row.values())):
                raise ValueError
        if sum(r["self_ns"] for r in functions.values()) > total:
            raise ValueError
        return data
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise RuntimeError("Invalid NovaTeX timing record") from exc


def timed_process(cmd, cwd, env, samples, timeout=120, *, pid_fd=None):
    """Collect this particular child's rusage, never the cumulative RUSAGE_CHILDREN."""
    sample = {"tool": Path(cmd[0]).name, "peak_rss_kib": None}
    samples.append(sample)
    start = time.monotonic()
    try:
        if WINDOWS_RSS:
            with subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
                try:
                    observer = WINDOWS_OBSERVER.get()
                    if observer is not None:
                        observer(child, Path(cmd[0]), sample)
                    stdout, stderr = child.communicate(timeout=timeout)
                except BaseException:
                    child.kill()
                    child.communicate()
                    raise
                sample["peak_rss_kib"] = windows_peak_kib(child)
                return subprocess.CompletedProcess(cmd, child.returncode, stdout, stderr)
        if not RSS_SUPPORTED:
            return subprocess.run(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=timeout)
        observe = [] if pid_fd is None else ["--pid-fd", str(pid_fd)]
        with subprocess.Popen([sys.executable, "-S", LAUNCHER, *observe, *cmd], cwd=cwd, env=env,
                              pass_fds=() if pid_fd is None else (pid_fd,),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, start_new_session=True) as launcher:
            try:
                result, log = launcher.communicate(timeout=timeout)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                os.killpg(launcher.pid, signal.SIGKILL)
                launcher.communicate()
                raise
        if launcher.returncode:
            raise RuntimeError(f"RSS launcher failed for {sample['tool']}")
        code, peak = map(int, result.split())
        sample["peak_rss_kib"] = math.ceil(peak / (1024 if sys.platform == "darwin" else 1))
        return subprocess.CompletedProcess(cmd, code, log, b"")
    finally:
        sample["ms"] = round((time.monotonic() - start) * 1000, 3)


def paired_summary(pairs):
    """Median paired difference with a deterministic percentile bootstrap."""
    deltas = [a["ms"] - b["ms"] for a, b in pairs]
    result = {"n": len(deltas), "median_delta_ms": None, "ci95_ms": None}
    if deltas:
        result["median_delta_ms"] = round(statistics.median(deltas), 3)
    if len(deltas) >= 30:
        rng = random.Random(1)
        draws = sorted(statistics.median(rng.choices(deltas, k=len(deltas))) for _ in range(10000))
        result["ci95_ms"] = [round(draws[i], 3) for i in (249, 9749)]
    return result
