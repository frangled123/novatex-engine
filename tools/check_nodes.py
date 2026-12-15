#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Require both the same observed node sequence and the same complete PDF."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

if __package__:
    from . import bench, bench_experiment, build_twins as native, check_twins
else:
    import bench
    import bench_experiment
    import build_twins as native
    import check_twins

FIXTURE = native.ROOT / "benchmarks/nodes"


def trace_rows(trace):
    groups = []
    for line in trace.splitlines():
        if line.startswith("P "):
            if not re.fullmatch(rf"P {len(groups) + 1} [1-9]\d*( D\d+)*", line):
                raise RuntimeError("Unexpected paragraph order or direct reference")
            groups.append([])
        elif groups and re.match(r"L \d+ -?\d+ TLT \d+ \d+ 0x[0-9a-f.]+p[+-]\d+ ", line):
            groups[-1].append(line)
        else:
            raise RuntimeError("Invalid line trace")
    if len(groups) != 4 or not all(groups):
        raise RuntimeError("Incomplete line trace")
    for index, lines in enumerate(groups, 201):
        if re.findall(r" A(\d+) ", " ".join(lines)) != [str(index)]:
            raise RuntimeError("Lost node attribute or identity")
    glyphs = [[re.findall(r" G(\d+)/", line) for line in group] for group in groups]
    if (glyphs[0] == glyphs[1] or not all(all(group) for group in glyphs)
            or " K1441793 " not in groups[1][0] or " K-" not in groups[0][0]):
        raise RuntimeError("Linked mutation did not change breakpoints")
    if not all(re.search(r" G45/\d+ disc/" + kind + " ", " ".join(groups[2]))
               for kind in ("1", "3")):
        raise RuntimeError("Expected manual and automatic line-end hyphens")
    if not all(part in " ".join(groups[3]) for part in
               (" G27700/", " G233/", " R+TRT ", " R-TRT ", " R+TLT ", " K8090 ")):
        raise RuntimeError("Missing script, direction or rounded kern")
    return [len(group) for group in groups]


def compare_trace(reference, observed):
    if observed != reference:
        first = next((i for i, (a, b) in enumerate(zip(reference, observed)) if a != b),
                     min(len(reference), len(observed)))
        raise RuntimeError(f"Node trace changed at offset {first}")


def check(out, report, paths, fmt, experiment="nodes"):
    source = (FIXTURE / "main.tex").read_bytes()
    callback = (FIXTURE / "observe.lua").read_bytes()
    report.update(source_sha256=bench.sha(source), callback_sha256=bench.sha(callback))
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        folder = Path(tmp)
        (folder / "observe.lua").write_bytes(callback)
        report["priming"] = bench.compile_document(paths["reference"], source, folder)
        report["priming"].update(bench.fingerprint(folder / "main.pdf", 120))
        report["priming"]["trace"] = (folder / "main.nodes").read_text()
    for mode, launcher in paths.items():
        folder = out / mode
        folder.mkdir()
        (folder / "observe.lua").write_bytes(callback)
        row = bench.compile_document(launcher, source, folder)
        report["traces"][mode] = row
        bench_experiment.check_sample(experiment, row, mode == "on")
        if row["passes"] != 1:
            raise RuntimeError("Unexpected extra pass in line trace")
        if mode == "on" and experiment == "nodes":
            marker, = row["processes"][0]["experiments"]
            if int(marker.split()[1]) < 4:
                raise RuntimeError("Missing line breaker activity")
        row["trace"] = (folder / "main.nodes").read_text()
        row["lines"] = trace_rows(row["trace"])
        row["manifest_sha256"] = bench.measurements.register_inputs(folder, report["manifests"])
        evidence = []
        row.update(bench.fingerprint(folder / "main.pdf", 120, evidence=evidence))
        if mode == "reference":
            original, before = row, evidence
            compare_trace(report["priming"]["trace"], row["trace"])
            if bench.differences(report["priming"], row):
                raise RuntimeError("Reference output changed after priming")
        else:
            row["differences"] = bench.compare(original, row, before, evidence, row)
            compare_trace(original["trace"], row["trace"])
            if row["differences"]:
                raise RuntimeError(f"Line break PDF changed in {mode}")
            check_twins.check_pair(original, row, report["manifests"], fmt, mode)
        print(mode, row["lines"], "lines", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--build", type=Path, default=native.ROOT / "out/nodes")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    bench.ENV.pop("NOVATEX_NODES", None)
    try:
        twins, root = args.twins.resolve(), args.build.resolve()
        paths, fmt = bench_experiment.engines(twins, root, "nodes")
        out = native.destination(args.output)
        report = bench.report_header(paths, 120, "line-traces")
        report.update(build=json.loads((twins / "build.json").read_text()),
                      experiment=json.loads((root / "nodes.json").read_text()),
                      traces={}, manifests={}, checked=False)
        for name in (__file__, bench_experiment.__file__):
            report["runner_sha256"][Path(name).name] = native.sha(Path(name))
        try:
            check(out, report, paths, fmt)
            bench_experiment.engines(twins, root, "nodes")
            report["checked"] = True
        finally:
            bench.save_report(report, out / "nodes.json")
        print("Node identity, attributes, line traces and PDFs agree")
    except (OSError, KeyError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"Node check failed. {exc}")


if __name__ == "__main__":
    main()
