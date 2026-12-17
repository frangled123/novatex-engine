#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Alternate standalone CLI processes with one normal and one retained TeX Live build."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

if __package__:
    from . import bench, bench_edits, bench_experiment, build_twins, canopy, package_preview
else:
    import bench
    import bench_edits
    import bench_experiment
    import build_twins
    import canopy
    import package_preview


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def plain(n):
    for i in range(n + 1):
        text = (r"\documentclass{article}\begin{document}Readings at the inlet. "
                + str(30+i) + r".\end{document}")
        yield "edit" if i else "seed", {"main.tex": text.encode()}, ["main.tex"]


def report_edits():
    previous = {}
    for step, files in canopy.revisions():
        yield step, files, [name for name in files if previous.get(name) != files[name]]
        previous = files


def check_pdf(pdf):
    fingerprint = bench.fingerprint(pdf, 120, include_words=True)
    with bench.pdf_semantics.pymupdf.open(pdf) as doc:
        fingerprint["glyphs"] = [bench.measurements.digest(bench.pdf_semantics.glyph_trace(p)) for p in doc]
    return fingerprint


def invoke(program, source, output, switches):
    start = time.monotonic()
    p = subprocess.run([sys.executable, "-I", program, source / "main.tex", "--output", output, *switches],
                       cwd=source.parent, env=bench.ENV, stdin=subprocess.DEVNULL, capture_output=True, timeout=210)
    elapsed = round(1000*(time.monotonic()-start), 3)
    require(not p.returncode, p.stderr.decode(errors="replace")[-900:])
    row = json.loads(p.stdout)
    path = output / row["output"]
    require(build_twins.sha(path) == row["sha256"], "Publication hash changed")
    return dict(row, ms=elapsed), path


def run(args):
    base = build_twins.destination(args.output)
    program = base / "current.pyz"
    package_preview.manage("build", program)
    strict = args.baseline.resolve() if args.baseline else program
    names = ["fresh", "retained", "strict", "native", "preview"]
    if args.canopy:
        names.append("audit")
    inputs = base / "input"
    inputs.mkdir()
    engine = bench.executable("lualatex")
    rows = []
    report = dict(checked=False, edits=rows, host=bench.measurements.host(), engine=build_twins.sha(Path(engine)),
                  current_sha=build_twins.sha(program), strict_sha=build_twins.sha(strict))
    try:
        sequence = report_edits() if args.canopy else bench_edits.history() if args.references else plain(args.runs)
        for i, (step, files, changed) in enumerate(sequence):
            order = names[i % len(names):] + names[:i % len(names)]
            if i // len(names) % 2:
                order.reverse()
            entry = dict(step=step, order=order, builds={}, **bench_edits.identify(files))
            rows.append(entry)
            for name in changed:
                (inputs / name).write_bytes(files[name])
            proofs = {}
            for role in order:
                path = base / role
                if role in ("fresh", "retained"):
                    if role == "fresh":
                        path = base / ("clean-" + str(i))
                    start = time.monotonic()
                    path.mkdir(exist_ok=True)
                    for name in (changed if role == "retained" else files):
                        (path / name).write_bytes(files[name])
                    before = bench.auxiliary_state(path) or None
                    result = {}
                    bench.compile_project(engine, path, result, before)
                    result["ms"] = round(1000*(time.monotonic()-start), 3)
                    pdf = path / "main.pdf"
                else:
                    options = ["--full" if role == "strict" else "--" + role]
                    if role == "audit":
                        options = ["--preview", "--audit"]
                    result, pdf = invoke(strict if role == "strict" else program, inputs, path, options)
                    require(result["verified"] == (role in ("strict", "audit")), "Wrong publication class")
                    if role == "audit":
                        require(0 < result["preview_ms"] < result["ms"], "Missing draft before audit")
                        proofs["audit-draft"] = check_pdf(path / ".novatex/preview.pdf")
                entry["builds"][role] = result
                proofs[role] = check_pdf(pdf)
            ref = proofs["fresh"]
            if args.canopy:
                require(len(ref["pages"]) == 9 and "Summary on page 9." in " ".join(ref["pages"][0]["words"]),
                        "Stale canopy reference")
                if i:
                    require(previous != ref["pages"], "Stale canopy output")
                previous = ref["pages"]
            for role, proof in proofs.items():
                errors = bench.differences(ref, proof)
                require(not errors and ref["glyphs"] == proof["glyphs"], f"{role} {errors}")
            if args.references:
                text = [" ".join(p["words"]) for p in ref["pages"]]
                expected = [2, 2] if i < 3 else [3, 3]
                targets = bench_edits.references(text, (base / f"clean-{i}/main.aux").read_text())
                require(all(t == expected for t in targets.values()), "Wrong printed or recorded reference")
                entry["targets"] = targets
            entry["differences"] = []
            print("Checked daily", i, step, {k: round(v["ms"]) for k, v in entry["builds"].items()}, flush=True)
        groups = {role: [item["builds"][role] for item in rows] for role in names}
        report["totals_ms"] = {k: round(sum(x["ms"] for x in g), 3) for k, g in groups.items()}
        report["edits_only"] = {k: bench.summary(g[1:]) for k, g in groups.items()}
        report["over_preview"] = {k: bench_experiment.ratio(list(zip(g[1:], groups["preview"][1:])))
                                  for k, g in groups.items() if k != "preview"}
        report["checked"] = True
    finally:
        bench.save_report(report, base / "daily.json")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--baseline", type=Path, help="trusted historical CLI archive for strict control")
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--references", action="store_true")
    mode.add_argument("--canopy", action="store_true", help="Six report builds, including the synchronous audit")
    mode.add_argument("--runs", type=int, default=1)
    opts = cli.parse_args()
    if not 1 <= opts.runs <= 100:
        cli.error("Use 1..100 edits")
    run(opts)
