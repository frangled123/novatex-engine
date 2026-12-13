#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Schedule independent complete documents. Keep every TeX and Lua stream serial."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import itertools
import math
import os
from pathlib import Path
import shutil
import statistics
import struct
import subprocess
import sys
import threading
import time
import zlib

import pymupdf
from pypdf import PdfReader

if __package__:
    from . import bench, bench_edits, build_twins as native, check_tokens, check_twins, measurements
else:
    import bench
    import bench_edits
    import build_twins as native
    import check_tokens
    import check_twins
    import measurements

SITES = {"Alder": 47, "Brook": 53, "Cove": 82, "Dune": 96}
DOCUMENTS = tuple(SITES)
ERRORS = ("line9", "line10")
ORDERS = tuple(itertools.permutations((1, 2, 4)))
ARGS = ("-interaction=nonstopmode", "-halt-on-error", "-file-line-error",
        "-no-shell-escape", "--nosocket", "-recorder", "main.tex")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def inputs():
    template = (bench.ROOT / "benchmarks/parallel/main.tex").read_bytes()
    error = (check_tokens.FIXTURE / "error.tex").read_bytes()
    projects = {site: {"main.tex": template,
                       "site.tex": (rf"\def\station{{{site}}}\def\reading{{{value}}}" + "\n").encode()}
                for site, value in SITES.items()}
    projects["line9"] = {"main.tex": error}
    projects["line10"] = {"main.tex": error.replace(br"\dispatch{2}", b"\\dispatch{1}\n\\dispatch{2}")}
    return projects


def runtime_env(folder, settings):
    # Each project has its own warmed cache, configuration and home. Never
    # switch the parent cwd or mutate process-global variables from a thread.
    env = dict(bench.ENV, **settings)
    for key, name in (("TEXMFVAR", "cache"), ("TEXMFCACHE", "cache"),
                      ("XDG_CACHE_HOME", "cache"), ("TEXMFCONFIG", "config"), ("HOME", "home")):
        env[key] = (folder / name).as_posix()
    return env


def snapshot(folder):
    data = {}
    for file in folder.rglob("*"):
        require(not file.is_symlink(), "Unexpected link in private resources")
        if file.is_file():
            data[file.relative_to(folder).as_posix()] = native.sha(file)
    return measurements.digest(data)


def object_order(data):
    # Fixture-specific control. Object streams are disabled in this document.
    reader = PdfReader(BytesIO(data), strict=True)
    require(not reader.xref_objStm, "Unexpected compressed object table")
    objects = sorted((offset, number, generation) for generation, refs in reader.xref.items()
                     for number, offset in refs.items() if number)
    require(objects and len({offset for offset, _, _ in objects}) == len(objects),
            "Missing or duplicate object offsets")
    for offset, number, generation in objects:
        require(data.startswith(f"{number} {generation} obj".encode(), offset), "Wrong xref offset")
    return [(number, generation) for _, number, generation in objects]


def streams(data):
    """Extract only single Flate page streams from the controlled fixture."""
    offsets = PdfReader(BytesIO(data), strict=True).xref[0]
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        for page in pdf:
            number, = page.get_contents()
            require(pdf.xref_get_key(number, "Filter") == ("name", "/FlateDecode"),
                    "Unexpected page filter")
            start = data.index(b"stream\n", offsets[number]) + len(b"stream\n")
            raw = pdf.xref_stream_raw(number)
            require(data.startswith(raw, start), "Wrong page stream offset")
            yield number, start, raw, pdf.xref_stream(number)


def compress(item):
    site, number, source = item
    return site, number, zlib.compress(source, level=9)


def probe_compression(documents):
    # Keep TeX's original writer and xref layout. A valid alternative encoding
    # must still fall back to the original bytes, even when the lengths agree.
    items = [(site, *item) for site, data in documents.items() for item in streams(data)]
    jobs = [(site, number, source) for site, number, _, _, source in items]
    rows = []
    for width in ORDERS[0]:
        copies = {site: bytearray(data) for site, data in documents.items()}
        fallback = []
        with ThreadPoolExecutor(max_workers=width) as pool:
            start = time.perf_counter_ns()
            results = list(pool.map(compress, jobs))
            elapsed = time.perf_counter_ns() - start
        for (site, number, offset, raw, source), (name, obj, payload) in zip(items, results, strict=True):
            require((site, number) == (name, obj), "Stream order changed")
            require(zlib.decompress(payload) == source, "Corrupt page stream")
            if payload != raw:
                fallback.append([site, number, "different-deflate-bytes"])
                continue
            copies[site][offset:offset + len(raw)] = payload
        require(copies == documents, "Reassembled PDF changed")
        rows.append(dict(workers=width, streams=len(jobs), compression_ns=elapsed, fallback=fallback,
                         order=[[name, obj] for name, obj, _ in results]))
        print("Page streams", width, "workers", len(jobs), "streams", len(fallback), "fallbacks")
    return rows


def check_trace(site, log, events):
    expected = [f"NV12-{kind}-{site}-{n}" for n in (1, 2) for kind in ("BEGIN", "LUA", "END")]
    actual = [line for line in log.splitlines() if line.startswith("NV12-")]
    require(actual == expected, f"Macro or Lua order changed in {site}")
    require(events == (expected[1] + "\n" + expected[4] + "\n").encode(),
            f"Missing, reordered or cross-project write in {site}")
    return actual


def inspect(folder, key, source, code, report):
    require(all((folder / name).read_bytes() == data for name, data in source.items()),
            f"Changed source in {key}")
    row = dict(bench_edits.identify(source), key=key, exit=code,
               manifest_sha256=measurements.register_inputs(folder, report["manifests"]))
    if report["build"]:
        files = report["manifests"][row["manifest_sha256"]]["files"]
        require([item["sha256"] for item in files if item["kind"] == "format"] ==
                [report["build"]["format_sha256"]], "Wrong loaded format")
    names = {p.name for p in folder.iterdir()}
    expected = set(source) | {"main.aux", "main.log", "main.fls"}
    log = (folder / "main.log").read_text(errors="replace")
    row["aux"] = bench.auxiliary_state(folder)
    if key in ERRORS:
        require(code == 1 and names == expected, "Wrong failure or partial output")
        row["diagnostic"] = check_tokens.context(log, source["main.tex"])
        require(row["diagnostic"].startswith(f"./main.tex:{key[4:]}:"), "Wrong diagnostic position")
        return row
    require(code == 0 and names == expected | {"main.pdf", "main.events"},
            f"Unexpected files or exit {code} in {key}")
    require(not bench.REPEAT.search(log) and not bench.BAD.search(log), f"Incomplete build in {key}")
    pdf, events = folder / "main.pdf", (folder / "main.events").read_bytes()
    row.update(trace=check_trace(key, log, events), events_sha256=bench.sha(events),
               objects=object_order(pdf.read_bytes()))
    row.update(bench.fingerprint(pdf, report["dpi"], include_words=True))
    require(len(row["pages"]) == 2, "Unexpected page count")
    for number, page in enumerate(row["pages"], 1):
        words = " ".join(page.pop("words"))
        require(f"Station {key}, survey {number}." in words and
                f"read {SITES[key]} centimetres." in words, "Wrong project output")
    return row


def verify(before, after):
    require(before["key"] == after["key"], "Output or diagnostic order changed")
    if "pages" in before:
        require("pages" in after and not bench.differences(before, after), "PDF semantics changed")
    for key in ("revision", "manifest_sha256", "exit", "aux", "diagnostic", "objects",
                "trace", "events_sha256", "pdf_sha256"):
        require(before.get(key) == after.get(key), f"Changed {key} in {before['key']}")


def engine_rss(pids):
    total = 0
    for pid in pids:
        try:
            status = (Path("/proc") / str(pid) / "status").read_text()
        except (FileNotFoundError, ProcessLookupError):
            continue  # Exited since the last read.
        for line in status.splitlines():
            if line.startswith("VmRSS:"):
                total += int(line.split()[1])
    return total


class Peak:
    """Sum concurrent engine RSS, excluding the driver and launchers."""

    def __init__(self):
        self.stop = threading.Event()
        self.record = {"peak_engines_kib": None, "samples": 0}
        self.thread = self.write = None

    def sample(self):
        pids = set()
        try:
            while not self.stop.is_set():
                try:
                    changes = os.read(self.read, 4096)
                except BlockingIOError:
                    changes = b""
                for pid, in struct.iter_unpack("<i", changes):
                    if pid > 0:
                        pids.add(pid)
                    else:
                        pids.discard(-pid)
                value = engine_rss(pids)
                if value:
                    self.record["peak_engines_kib"] = max(value, self.record["peak_engines_kib"] or 0)
                    self.record["samples"] += 1
                self.stop.wait(.01)
        except (ValueError, OSError, struct.error) as exc:
            self.record.update(peak_engines_kib=None, unavailable=type(exc).__name__)

    def __enter__(self):
        if sys.platform != "linux" or not measurements.POSIX_RSS:
            self.record["unavailable"] = "linux-only"
        elif not Path("/proc/self/status").is_file():
            self.record["unavailable"] = "missing-procfs"
        else:
            self.read, self.write = os.pipe()
            os.set_blocking(self.read, False)
            self.thread = threading.Thread(target=self.sample)
            self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        if self.thread:
            self.thread.join()
            os.close(self.write)
            os.close(self.read)
        if not self.record["peak_engines_kib"]:
            self.record.setdefault("unavailable", "no-samples")


def launch(key, folder, args, env, epoch, pid_fd=None):
    started = time.perf_counter_ns()
    samples = []
    result = measurements.timed_process([*args, *ARGS], folder, env, samples, pid_fd=pid_fd)
    finished = time.perf_counter_ns()
    if key in ERRORS:
        terminal = (result.stdout + result.stderr).decode(errors="replace").replace("\r\n", "\n")
        samples[0]["diagnostic"] = check_tokens.context(terminal, (folder / "main.tex").read_bytes())
    return dict(key=key, exit=result.returncode, **samples[0],
                start_ns=started - epoch, finish_ns=finished - epoch,
                latency_ms=round((finished - epoch) / 1e6, 3))


def schedule(jobs, width):
    with Peak() as memory, ThreadPoolExecutor(max_workers=width) as pool:
        epoch = time.perf_counter_ns()
        # All tasks are submitted before waiting. The ordered future list
        # defines the observable order, even when the last task finishes first.
        futures = [pool.submit(launch, *job, epoch, memory.write) for job in jobs]
        results = [future.result() for future in futures]
        elapsed = time.perf_counter_ns() - epoch
    finished = sorted(results, key=lambda row: row["finish_ns"])
    edges = [(r["start_ns"], 1) for r in results] + [(r["finish_ns"], -1) for r in results]
    active = max(itertools.accumulate(change for _, change in sorted(edges)))
    require(1 <= active <= width, "Wrong worker limit")
    return dict(workers=width, active=active, elapsed_ms=round(elapsed / 1e6, 3),
                completion=[r["key"] for r in finished], processes=results, memory=memory.record)


class Trial:
    def __init__(self, root, settings, engines, report):
        self.root, self.settings, self.engines, self.report = root, settings, engines, report
        self.projects = inputs()
        self.resources = root / "resources"
        self.baseline = {}

    def warm(self):
        folder, runtime = self.root / "startup", self.resources / "start"
        folder.mkdir()
        for name in ("cache", "config", "home"):
            (runtime / name).mkdir(parents=True)
        key = DOCUMENTS[0]
        for name, data in self.projects[key].items():
            (folder / name).write_bytes(data)
        result = launch(key, folder, self.engines["reference"], runtime_env(runtime, self.settings),
                        time.perf_counter_ns())
        self.report["startup"] = result
        inspect(folder, key, self.projects[key], result["exit"], self.report)
        self.report["resources_sha256"] = snapshot(runtime)
        for key in self.projects:
            shutil.copytree(runtime, self.resources / key)

    def batch(self, group, index, width, keys):
        name = f"{group}-{index}-{width}"
        print(name, flush=True)
        root = self.root / name
        jobs = []
        args = self.engines["reference" if group == "reference" else "candidate"]
        for key in keys:
            folder = root / key
            folder.mkdir(parents=True)
            for filename, data in self.projects[key].items():
                (folder / filename).write_bytes(data)
            jobs.append((key, folder, args, runtime_env(self.resources / key, self.settings)))
        row = schedule(jobs, width)
        row.update(group=group, index=index, input_order=keys, verified=False)
        self.report["batches"].append(row)
        start = time.perf_counter_ns()
        results = []
        for expected, proc in zip(keys, row["processes"], strict=True):
            require(proc["key"] == expected, "Result was delivered out of order")
            require(snapshot(self.resources / expected) == self.report["resources_sha256"],
                    f"Unexpected cache write in {expected}")
            doc = inspect(root / expected, expected, self.projects[expected], proc["exit"], self.report)
            require(doc.get("diagnostic") == proc.get("diagnostic"), "Terminal/log diagnostic mismatch")
            if group == "reference":
                self.baseline[expected] = doc
            else:
                verify(self.baseline[expected], doc)
            results.append(doc)
        row["output_order"] = [item["key"] for item in results]
        row["diagnostics"] = [item["diagnostic"] for item in results if "diagnostic" in item]
        row["outputs_sha256"] = measurements.digest(results)
        row["verify_ms"] = round((time.perf_counter_ns() - start) / 1e6, 3)
        row["verified"] = True
        if group == "run":
            row["documents_per_second"] = 1000 * len(results) / row["elapsed_ms"]
        print("Verified", name, "peak active", row["active"], "returned", *row["output_order"], flush=True)

    def run(self, runs, warmups):
        self.warm()
        self.batch("reference", 0, 1, DOCUMENTS + ERRORS)
        self.report["reference"] = self.baseline
        self.report["zlib"] = zlib.ZLIB_RUNTIME_VERSION
        self.report["compression"] = probe_compression({
            site: (self.root / "reference-0-1" / site / "main.pdf").read_bytes() for site in DOCUMENTS})
        for width in ORDERS[0]:
            self.batch("diagnostics", 0, width, ("line10", "Cove", "line9", "Alder"))
        for index in range(-warmups, runs):
            for width in ORDERS[index % len(ORDERS)]:
                self.batch("warmup" if index < 0 else "run", index, width, DOCUMENTS)
        self.report["summary"] = summarize(self.report["batches"])
        print("Batch RSS", self.report["batches"][0]["memory"], flush=True)


def distribution(values):
    if any(value is None for value in values):
        return None
    n = len(values)
    return {"n": n, "p50": round(statistics.median(values), 4),
            "p95": round(sorted(values)[math.ceil(.95 * n) - 1], 4) if n >= 20 else None,
            "max": round(max(values), 4)}


def summarize(batches):
    require(all(row["verified"] for row in batches), "Unverified observations")
    groups = {width: [row for row in batches if row["group"] == "run" and row["workers"] == width]
              for width in ORDERS[0]}
    require(len({row["outputs_sha256"] for rows in groups.values() for row in rows}) == 1,
            "Inconsistent document batches")
    summary = {}
    for width, rows in groups.items():
        require(rows and [r["index"] for r in rows] == list(range(len(groups[1]))), "Incomplete blocks")
        require(all(tuple(row["output_order"]) == DOCUMENTS and len(row["processes"]) == len(DOCUMENTS)
                    for row in rows), "Incomplete project list")
        jobs = [job for row in rows for job in row["processes"]]
        stats = summary[str(width)] = {
            "batch_ms": distribution([r["elapsed_ms"] for r in rows]),
            "latency_ms": distribution([job["latency_ms"] for job in jobs]),
            "service_ms": distribution([job["ms"] for job in jobs]),
            "documents_per_second": distribution([r["documents_per_second"] for r in rows]),
            "engine_peak_kib": distribution([job["peak_rss_kib"] for job in jobs]),
            "simultaneous_peak_kib": distribution([r["memory"]["peak_engines_kib"] for r in rows]),
            "max_active": max(r["active"] for r in rows),
        }
        if width > 1:
            stats["paired_batch_savings_ms"] = measurements.paired_summary(
                ({"ms": a["elapsed_ms"]}, {"ms": b["elapsed_ms"]})
                for a, b in zip(groups[1], rows, strict=True))
    return summary


def engines(twins):
    if twins is None:
        installed = bench.executable("lualatex")
        return {key: (installed,) for key in native.PROGRAMS}, {}, None
    _, build = check_twins.verify_install(twins)
    settings, configs = native.runtime(twins, create=False)
    require(configs == build["texmf_cnf_sha256"], "TeX configuration changed")
    paths = {key: (str(twins / "bin" / name), "--progname=lualatex", "--fmt=lualatex")
             for key, name in native.PROGRAMS.items()}
    return paths, settings, build


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--installed", action="store_true")
    mode.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--warmups", type=int, default=0)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.runs < 1 or args.warmups < 0:
        parser.error("Use positive runs and nonnegative warmups")
    try:
        twins = None if args.installed else args.twins.resolve()
        paths, settings, build = engines(twins)
        out = native.destination(args.output)
        report = bench.report_header({k: v[0] for k, v in paths.items()}, 120, "independent-documents")
        report.update(build=build, batches=[], manifests={}, checked=False,
                      runs=args.runs, warmups=args.warmups, installed=args.installed)
        for filename in (__file__, check_tokens.__file__, bench_edits.__file__, check_twins.__file__,
                         native.__file__):
            report["runner_sha256"][Path(filename).name] = native.sha(Path(filename))
        try:
            Trial(out, settings, paths, report).run(args.runs, args.warmups)
            require(engines(twins) == (paths, settings, build), "Changed engine settings")
            for role, cmd in paths.items():
                require(native.sha(Path(cmd[0])) == report["engines"][role]["sha256"], "Changed executable")
            report["checked"] = True
        finally:
            bench.save_report(report, out / "parallel.json")
        print("All independent batches verified", report["summary"], flush=True)
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Parallel check failed. {exc}")


if __name__ == "__main__":
    main()
