#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compare complete PDFs built from the repository's trusted, public fixtures."""

import argparse
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
import zlib

if __package__:
    from . import measurements, pdf_semantics
else:
    import measurements
    import pdf_semantics

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "benchmarks" / "cases"
NAMES = sorted(p.stem for p in CASES.glob("*.tex"))
WORKLOADS = ROOT / "benchmarks" / "workloads"
EXTENDED = ["long", "bibliography", "effects"]
SEMANTICS = {"symbols": ROOT / "benchmarks/semantics/math.tex",
             "table": ROOT / "benchmarks/semantics/table.tex"}
SUITES = {"all": NAMES, "extended": EXTENDED, "semantics": list(SEMANTICS)}
ENV = dict(os.environ, TZ="UTC", SOURCE_DATE_EPOCH="1735689600", FORCE_SOURCE_DATE="1")
REPEAT = re.compile(
    r"Rerun to get|Rerun LaTeX|Label\(s\) may have changed|There were undefined (?:references|citations)"
    r"|(?:Reference|Citation) .+? undefined|Please \(re\)run", re.I
)
BAD = re.compile(r"Missing character:|Overfull \\[hv]box|LaTeX Font Warning:|multiply defined", re.I)
AUX = (".aux", ".toc", ".out", ".lof", ".lot", ".bcf", ".bbl")
MAX_PASSES = 5


sha = measurements.sha


def run(cmd, cwd, samples=None):
    if samples is None:
        p = subprocess.run(cmd, cwd=cwd, env=ENV, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    else:
        p = measurements.timed_process(cmd, cwd, ENV, samples)
    if p.returncode:
        detail = (p.stdout[-950:] + p.stderr[-500:]).decode("utf-8", "replace")
        raise RuntimeError(f"{Path(cmd[0]).name} exited {p.returncode}\n{detail}")
    if samples is not None:
        timing = measurements.parse_profile(p.stdout + p.stderr)
        if timing is not None:
            samples[-1]["profile"] = timing
        for line in (p.stdout + p.stderr).splitlines():
            if line.startswith((b"NOVATEX_FORMAT_V1 ", b"NOVATEX_TOKENS_V1 ", b"NOVATEX_NODES_V1 ",
                                b"NOVATEX_DISPATCH_V1 ", b"NOVATEX_READAHEAD_V1 ", b"NOVATEX_ARGUMENT_V1 ",
                                b"NOVATEX_SLOTS_V1 ")):
                samples[-1].setdefault("experiments", []).append(line.decode("ascii", "replace"))
    return p.stdout


def executable(name):
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"Missing executable: {name}")
    # Retain the invocation name. TeX selects a format based on argv[0].
    return os.path.abspath(path)


def auxiliary_state(folder):
    return {ext: sha(p.read_bytes()) for ext in AUX if (p := folder / ("main" + ext)).exists()}


def compile_document(engine, source, folder):
    (folder / "main.tex").write_bytes(source)
    result = {}
    compile_project(engine, folder, result)
    return result


def compile_project(engine, folder, result, previous=None):
    """Build staged sources. Keep timings even if a pass or validation fails."""
    # The native Windows pair passes a fixed argv directly, without a shell wrapper.
    command = engine if isinstance(engine, tuple) else (engine,)
    args = [*command, "-interaction=nonstopmode", "-halt-on-error", "-file-line-error",
            "-no-shell-escape", "--nosocket", "-recorder", "main.tex"]
    elapsed = []
    processes = result["processes"] = []
    bibliography = (folder / "sources.bib").is_file()
    start = time.perf_counter_ns()
    for index in range(1, MAX_PASSES + 1):
        before = time.perf_counter_ns()
        try:
            pdf = folder / "main.pdf"
            pdf.unlink(missing_ok=True)
            (folder / "main.log").unlink(missing_ok=True)
            run(args, folder, processes)
            log = (folder / "main.log").read_text(errors="replace")
            if issue := BAD.search(log):
                raise RuntimeError("Unexpected diagnostic: " + log[issue.start():].splitlines()[0])
            if bibliography and index == 1:
                run([executable("bibtex"), "main"], folder, processes)
                if "Warning--" in (folder / "main.blg").read_text(errors="replace"):
                    raise RuntimeError("BibTeX warning in bibliography fixture")
            current = auxiliary_state(folder)
            # On a retained tree even pass one can invalidate an existing label.
            changed = previous != current if previous is not None else bool(current.keys() - {".aux"})
            previous = current
            if not changed and not REPEAT.search(log):
                if not pdf.is_file() or not pdf.stat().st_size:
                    raise RuntimeError("No PDF after successful exit")
                result["aux"] = current
                return
        finally:
            end = time.perf_counter_ns()
            elapsed.append(round((end - before) / 1e6, 3))
            result.update(ms=round((end - start) / 1e6, 3), passes=index, passes_ms=elapsed)
            result["peak_rss_kib"] = max((p["peak_rss_kib"] for p in processes
                                          if p["peak_rss_kib"] is not None), default=None)
    raise RuntimeError(f"References did not converge in {MAX_PASSES} passes")


def bbox_layout(pdf):
    def extract(path):
        command = ["pdftotext", "-enc", "UTF-8", "-bbox-layout", path.name, "-"]
        return ET.fromstring(run(command, path.parent))

    try:
        return extract(pdf), None
    except (RuntimeError, ET.ParseError) as exc:
        # Some Poppler versions fail while writing the XHTML metadata for hyperref.
        # Never substitute a second text reader or change the PDF under test.
        with tempfile.TemporaryDirectory(prefix="novatex-bbox-") as temp:
            copy = Path(temp) / "layout.pdf"
            shutil.copyfile(pdf, copy)
            if not pdf_semantics.clear_empty_info(copy):
                raise
            reason = f"{type(exc).__name__}: retry without empty Info fields"
            print("pdftotext", reason, file=sys.stderr)
            return extract(copy), reason


def fingerprint(pdf, dpi, *, include_words=False, evidence=None):
    directory = pdf.parent
    data = pdf.read_bytes()
    if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-1024:]:
        raise RuntimeError("Invalid or incomplete PDF")
    info = run(["pdfinfo", pdf.name], directory)
    count = re.search(rb"(?m)^Pages:\s+(\d+)", info)
    if not count or int(count[1]) < 1:
        raise RuntimeError("Invalid page count")
    tree, retry = bbox_layout(pdf)
    pages = tree.findall(".//{*}page")
    if len(pages) != int(count[1]):
        raise RuntimeError("Poppler page counts disagree")
    result = []
    for number, page in enumerate(pages, 1):
        words = [("".join(w.itertext()), *[w.get(k) for k in ("xMin", "yMin", "xMax", "yMax")])
                 for w in page.findall(".//{*}word")]
        command = ["pdftoppm", "-f", str(number), "-l", str(number),
                   "-singlefile", "-r", str(dpi), pdf.name]
        pixels = run(command, directory)
        if not pixels.startswith(b"P6"):
            raise RuntimeError(f"No RGB data for page {number}")
        text = [w[0] for w in words]
        result.append({"size_pt": [page.get("width"), page.get("height")],
                       "text": sha(json.dumps(text).encode()),
                       "positions": sha(json.dumps([w[1:] for w in words]).encode()),
                       "pixels": sha(pixels)})
        if include_words:
            result[-1]["words"] = text
        if evidence is not None:
            evidence.append({"words": words, "ppm": zlib.compress(pixels, level=1), "dpi": dpi})
    semantics = pdf_semantics.inspect_pdf(data, result, evidence)
    if retry:
        semantics["bbox_retry"] = retry
    return {"pdf_sha256": sha(data), "pages": result, **semantics}


def differences(a, b):
    failures = []
    if a.get("aux") != b.get("aux"):
        failures.append("auxiliary output")
    if len(a["pages"]) != len(b["pages"]):
        failures.append("page count")
    for field in pdf_semantics.DOCUMENT_FIELDS:
        if a.get(field) != b.get(field):
            failures.append(field)
    for number, (left, right) in enumerate(zip(a["pages"], b["pages"]), 1):
        for key in pdf_semantics.PAGE_FIELDS:
            if left.get(key) != right.get(key):
                failures.append(f"p{number} {key}")
    return failures


def compare(reference, candidate, left, right, record):
    """Retain a small, actionable diagnostic before discarding the temporary evidence."""
    failures = differences(reference, candidate)
    if failures and "first_difference" not in record:
        first = pdf_semantics.locate(reference, candidate, left, right)
        if first:
            record["first_difference"] = first
    return failures


def summary(rows):
    values = sorted(row["ms"] for row in rows)
    report = {"n": len(rows), "p50_ms": round(statistics.median(values), 3),
              "p95_ms": values[math.ceil(.95 * len(rows)) - 1] if len(rows) >= 20 else None}
    if all(row.get("peak_rss_kib") is not None for row in rows):
        peaks = [row["peak_rss_kib"] for row in rows]
        report.update(p50_peak_rss_kib=statistics.median(peaks), max_peak_rss_kib=max(peaks))
    return report


def measure(case, engines, runs, warmups, dpi, *, fixture=None):
    fixtures = WORKLOADS if case in EXTENDED else CASES
    source = (fixture or SEMANTICS.get(case, fixtures / (case + ".tex"))).read_bytes()
    manifests = {}
    results = {name: [] for name in engines}
    failures = []
    baseline = None
    for i in range(-warmups, runs):
        names = list(engines)
        evidence = {name: [] for name in names}
        if i % 2:
            names.reverse()
        for name in names:
            with tempfile.TemporaryDirectory(prefix="novatex-") as tmp:
                folder = Path(tmp)
                if case == "bibliography":
                    shutil.copyfile(WORKLOADS / "sources.bib", folder / "sources.bib")
                output = compile_document(engines[name], source, folder)
                output["manifest_sha256"] = measurements.register_inputs(folder, manifests)
                if case == "effects":
                    events = (folder / "main.events").read_bytes()
                    if events != b"survey\n" * output["passes"]:
                        raise RuntimeError("Expected one Lua file write per pass")
                    output["aux"][".events"] = sha(events)
                output.update(fingerprint(folder / "main.pdf", dpi, evidence=evidence[name]))
            if baseline is None and name == "reference":
                baseline = output
                baseline_evidence = evidence[name]
            results[name].append(output)
        ref = results["reference"][-1]
        for name in names:
            sample = results[name][-1]
            for delta in compare(baseline, sample, baseline_evidence, evidence[name], sample):
                failures.append(f"run {i + 1} {name} {delta}")
        if case == "refs" and ref["passes"] < 2:
            failures.append("Forward-reference control did not run twice")
        if case == "long" and len(ref["pages"]) != 24:
            failures.append("Expected all 24 survey pages")
        if case == "bibliography" and (ref["passes"] < 3 or ".bbl" not in ref["aux"]):
            failures.append("Expected a resolved BibTeX bibliography")
    record = {"case": case, "source_sha256": sha(source), "failures": failures,
              "manifests": manifests, "results": {}}
    for name, all_rows in results.items():
        rows = all_rows[warmups:]
        record["results"][name] = {**summary(rows), "samples": rows, "warmup_samples": all_rows[:warmups]}
    if "candidate" in results and not failures:
        record["reference_minus_candidate"] = measurements.paired_summary(
            zip(results["reference"][warmups:], results["candidate"][warmups:]))
    return record


def parse_options(ap):
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--warmups", type=int, default=0)
    ap.add_argument("--dpi", type=int, default=120)
    ap.add_argument("--output", type=Path, help="Save JSON in a new file")
    a = ap.parse_args()
    if a.runs < 1 or a.warmups < 0 or not 36 <= a.dpi <= 600:
        ap.error("runs >= 1, warmups >= 0, 36 <= dpi <= 600")
    if a.output and a.output.exists():
        ap.error("output already exists")
    return a


def report_header(engines, dpi, mode, extra_tools=()):
    versions = {}
    for name, binary in engines.items():
        versions[name] = {"name": Path(binary).name, "sha256": sha(Path(binary).read_bytes()),
                          "version": run([binary, "--version"], ROOT).decode().splitlines()[0]}
    tools = {}
    for tool in ("pdfinfo", "pdftotext", "pdftoppm", *extra_tools):
        binary = executable(tool)
        flag = "--version" if tool in extra_tools else "-v"
        version = subprocess.run([binary, flag], capture_output=True, timeout=10, check=True)
        tools[tool] = {"sha256": sha(Path(binary).read_bytes()),
                       "version": (version.stdout or version.stderr).decode().splitlines()[0]}
    return {"schema": 3, "system": platform.system(), "arch": platform.machine(),
            "host": measurements.host(), "tools": tools, "source_date_epoch": ENV["SOURCE_DATE_EPOCH"],
            "rss_scope": measurements.RSS_SCOPE,
            "runner_sha256": {p.name: sha(p.read_bytes()) for p in
                              (Path(__file__), Path(measurements.__file__), measurements.LAUNCHER,
                               Path(pdf_semantics.__file__))},
            "pdf_readers": pdf_semantics.VERSIONS,
            "engines": versions, "poppler": tools["pdfinfo"]["version"],
            "dpi": dpi, "mode": mode}


def save_report(report, output):
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)
            f.write("\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", choices=NAMES + EXTENDED + list(SEMANTICS) + list(SUITES), default="core")
    ap.add_argument("--reference", default="lualatex")
    ap.add_argument("--candidate", help="Executable path or name, with the same CLI as lualatex")
    a = parse_options(ap)
    engines = {"reference": executable(a.reference)}
    if a.candidate:
        engines["candidate"] = executable(a.candidate)
    cases = SUITES.get(a.case, [a.case])
    extra = ("bibtex", "kpsewhich") if "bibliography" in cases else ()
    report = report_header(engines, a.dpi, "fresh-project-process", extra)
    report["cases"] = []
    for case in cases:
        print("Checking", case, file=sys.stderr, flush=True)
        entry = measure(case, engines, a.runs, a.warmups, a.dpi)
        report["cases"].append(entry)
        print(case, {name: r["p50_ms"] for name, r in entry["results"].items()},
              "ms", entry["failures"] or "OK", flush=True)
        for name, results in entry["results"].items():
            for sample in results["warmup_samples"] + results["samples"]:
                if "first_difference" in sample:
                    print(case, name, json.dumps(sample["first_difference"], ensure_ascii=False),
                          file=sys.stderr)
    save_report(report, a.output)
    return int(any(item["failures"] for item in report["cases"]))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError, ET.ParseError) as exc:
        print(f"NovaTeX check failed: {exc}", file=sys.stderr)
        sys.exit(2)
