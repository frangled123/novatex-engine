#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the installed engine, including a real cold fallback and failed revision."""

import argparse
import json
from pathlib import Path
import platform
import struct
import subprocess
import sys
import tempfile

if __package__:
    from . import bench, bench_edits, bench_session as replay, check_tokens, publication, session
else:
    import bench
    import bench_edits
    import bench_session as replay
    import check_tokens
    import publication
    import session


PE_ARCH = {0xAA64: "arm64", 0x8664: "x64", 0x14C: "x86"}


def pe_arch(path):
    with path.open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise ValueError("Not a PE image")
        stream.seek(60)
        stream.seek(struct.unpack("<I", stream.read(4))[0])
        if stream.read(4) != b"PE\0\0":
            raise ValueError("No PE header")
        return PE_ARCH.get(struct.unpack("<H", stream.read(2))[0], "unknown")


def architectures(engine):
    if sys.platform == "win32":
        import ctypes
        process, native = ctypes.c_ushort(), ctypes.c_ushort()
        detect = ctypes.WinDLL("kernel32", use_last_error=True).IsWow64Process2
        if not detect(ctypes.c_void_p(-1), ctypes.byref(process), ctypes.byref(native)):
            raise ctypes.WinError(ctypes.get_last_error())
        host = PE_ARCH[native.value]
        tex = pe_arch(Path(engine))
        return dict(host=host, python=PE_ARCH[process.value or native.value],
                    tex=tex, mode="unknown" if tex == "unknown" else
                    "native" if host == tex else "emulated")
    host = platform.machine().lower()
    translated = False
    if sys.platform == "darwin":
        translated = subprocess.run(["sysctl", "-in", "sysctl.proc_translated"],
                                    capture_output=True, text=True).stdout.strip() == "1"
        if translated:
            host = "arm64"
    image = subprocess.check_output(["file", "-Lb", engine], text=True).strip()
    with tempfile.TemporaryDirectory(dir=bench.ROOT / "out") as tmp:
        probe = Path(tmp) / "arch.lua"
        probe.write_text('io.write(os.uname().machine, "\\n")\n')
        machine = subprocess.check_output([engine, "--luaonly", probe.name], cwd=tmp,
                                          text=True, timeout=30).strip()
    if machine not in ("aarch64", "arm64", "x86_64"):
        raise RuntimeError("Unknown LuaHBTeX machine type")
    return dict(host=host, python=platform.machine(), image=image, tex=machine,
                mode="native" if machine == host else "translated")


def verify(entry, clean, cold, sources, report):
    rows = entry["builds"]
    evidence = {}
    for label, path in (("clean", clean), ("session", cold)):
        replay.inspect(path, rows[label], sources, report, evidence.setdefault(label, []))
        if rows[label]["passes"] < 2:
            raise RuntimeError("Expected multiple passes for the forward reference")
    entry["differences"] = bench.compare(rows["clean"], rows["session"], evidence["clean"],
                                         evidence["session"], entry)
    if entry["differences"] or rows["clean"]["manifest_sha256"] != rows["session"]["manifest_sha256"]:
        raise RuntimeError("Rebuilt PDF or input trace differs from a fresh build")
    entry["differences"] = {}
    for row in rows.values():
        row["status"] = "verified"


def check_fallback(root, report, engine):
    sources = replay.edit(replay.original(), "last")
    clean, cold = root / "clean project", root / "fallback project"
    rows = {"clean": {}, "session": {}}
    entry = dict(bench_edits.identify(sources), builds=rows)
    report["revision"] = entry
    paths = {"reference": engine}
    worker = session.Session(None, engine, root / "unavailable worker")
    try:
        worker.start()
    except session.Declined as reason:
        expected = str(reason)
    else:
        raise RuntimeError("Unexpected worker start")
    if sys.platform != "linux" and expected != "linux-only":
        raise RuntimeError("Platform guard was bypassed")
    replay.full(paths, clean, rows["clean"], sources, cold=True)
    folder = replay.attempt(worker, paths, cold, rows["session"], sources)
    if (folder != cold or rows["session"].get("decision") != "fallback"
            or rows["session"].get("reason") != expected):
        raise RuntimeError("Lost reason for full rebuild")
    verify(entry, clean, cold, sources, report)
    publisher = publication.Publication(root / "verified output")
    publisher.commit(publisher.begin(sources), entry, cold)
    saved = publisher.pdf.read_bytes()
    request = publisher.begin(sources)
    publisher.cancel(request)
    try:
        publisher.commit(request, entry, cold)
    except publication.Refused as exc:
        if str(exc) != "superseded":
            raise
    else:
        raise RuntimeError("Cancelled request was published")
    report["error"] = check_tokens.check_error(root, engine, "reference")
    if saved != publisher.pdf.read_bytes() or bench.sha(saved) != rows["session"]["pdf_sha256"]:
        raise RuntimeError("A failed or cancelled request changed the last good PDF")
    # Correct the actual failing folder, keeping any auxiliary files left by TeX.
    fixed, reference = root / "error-reference", root / "retry reference"
    revised = replay.original()
    retry = publisher.begin(revised)
    checked = report["retry"] = dict(bench_edits.identify(revised),
                                      builds={"clean": {}, "session": {}})
    replay.full(paths, fixed, checked["builds"]["session"], revised)
    replay.full(paths, reference, checked["builds"]["clean"], revised, cold=True)
    verify(checked, reference, fixed, revised, report)
    publisher.commit(retry, checked, fixed)
    if publisher.pdf.read_bytes() == saved or publisher.pdf.read_bytes() != (fixed / "main.pdf").read_bytes():
        raise RuntimeError("Corrected revision was not published")
    print("Fallback", expected, "verified", len(rows["session"]["pages"]), "pages",
          rows["session"]["passes"], "passes", rows["session"]["peak_rss_kib"], "KiB")
    print("Diagnostic", report["error"]["context"].splitlines()[0], "cancellation and retry passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = args.output.resolve()
    if not root.is_relative_to(bench.ROOT / "out"):
        parser.error("Use a new directory below out/")
    root.mkdir(parents=True)
    engine = bench.executable("lualatex")
    report = bench.report_header({"reference": engine}, 120, "portability")
    report.update(architectures=architectures(engine), manifests={}, checked=False)
    print(platform.system(), report["architectures"], report["rss_scope"], flush=True)
    try:
        check_fallback(root, report, engine)
        report["checked"] = True
    finally:
        bench.save_report(report, root / "platform.json")


if __name__ == "__main__":
    main()
