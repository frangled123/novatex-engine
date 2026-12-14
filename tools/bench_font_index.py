#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Time a private file-font resolver on the unmodified public math fixture."""

import argparse
import itertools
from pathlib import Path
import random
import shutil
import statistics
import tempfile
import time

if __package__:
    from . import bench, bench_optimized as opt, check_startup as startup, check_font_seed as fonts
else:
    import bench
    import bench_optimized as opt
    import check_startup as startup
    import check_font_seed as fonts

native, require = opt.native, opt.require
ORIGINAL = "daae18621f72a8604fab79d42b82ff201f098fcb45f2b8cdb49df403516c79d1"
CONFIG = b"[db]\nlocation-precedence = local\nscan-local = false\n"
PHASES = ("empty", "generic", "edit")
clock = time.perf_counter_ns


def elapsed(t):
    return round((clock() - t) / 1e6, 3)


def select(source, phase, enabled):
    if not enabled:
        return "disabled"
    if bench.sha(startup.MATH) != ORIGINAL or phase not in PHASES or source != revision(phase):
        return "unreviewed-source"
    # No reason to change name lookup once a real names database already exists.
    return "file-only" if phase == "empty" else "existing-index"


def revision(phase):
    if phase != "edit":
        return startup.MATH
    return startup.changed(startup.MATH, [(b"two symbols", b"two signs")])


def prepare(root, twins, mode):
    root.mkdir()
    (root / "bin").mkdir()
    settings, _ = native.runtime(root)
    settings["TEXFORMATS"] = str(twins / "formats")
    settings["XDG_CONFIG_HOME"] = str(root / "config")
    role = "reference" if mode == "reference" else "candidate"
    return str(native.wrapper(root, role, settings, binary_root=twins))


def generic(root, twins):
    """Create general resources with a different document, never typeset the target here."""
    start = clock()
    launcher = prepare(root, twins, "reference")
    project = root / "core"
    project.mkdir()
    source = (bench.CASES / "core.tex").read_bytes()
    row = bench.compile_document(launcher, source, project)
    files = fonts.inventory(root / "cache")
    require(files and not any("xits" in f.lower() for f in files), "Generic cache contains XITS")
    row.update(total_ms=elapsed(start), source_sha256=bench.sha(source), files=files)
    return row


def build(root, twins, mode, phase, pool, creation):
    t = clock()
    source = revision(phase)
    runtime = root / (mode + ("-cold" if phase == "empty" else "-general"))
    path = runtime / "book"
    if phase == "edit":
        launcher = str(runtime / "bin" / (("reference" if mode == "reference" else "candidate") + "-lualatex"))
        previous = bench.auxiliary_state(path)
        require(previous and (path / "main.tex").read_bytes() == startup.MATH, "Not a retained project")
    else:
        launcher = prepare(runtime, twins, mode)
        path.mkdir()
        previous = None
    setup = elapsed(t)
    before = clock()
    files = sorted(p.name for p in path.iterdir())
    require(not files or (phase == "edit" and set(files) == {"main." + ext for ext in
            ("tex", "aux", "pdf", "log", "fls")}), "Unexpected project input")
    decision = select(source, phase, mode == "on")
    scanned = elapsed(before)
    before = clock()
    source_hash = bench.sha(source)
    if phase == "generic":
        require(fonts.inventory(pool) == creation["files"], "Changed general cache")
    fingerprint = elapsed(before)
    before = clock()
    if phase == "generic":
        shutil.copytree(pool, runtime / "cache", dirs_exist_ok=True)
        require(fonts.inventory(runtime / "cache") == creation["files"], "Copy changed")
    if decision == "file-only":
        (path / "luaotfload.conf").write_bytes(CONFIG)
    (path / "main.tex").write_bytes(source)
    materialize = elapsed(before)
    result = {}
    bench.compile_project(launcher, path, result, previous)
    ready = elapsed(t)
    before = clock()
    require((path / "main.tex").read_bytes() == source, "Changed source")
    fls = (path / "main.fls").read_text(errors="replace").splitlines()
    reads = [s[6:] for s in fls if s.startswith("INPUT ")]
    if decision == "file-only":
        require(any((path / p).resolve() == path / "luaotfload.conf" for p in reads)
                and (path / "luaotfload.conf").read_bytes() == CONFIG, "Missing resolver control")
    font_reads = [p for p in reads if Path(p).suffix.lower() in (".otf", ".ttf", ".ttc")]
    manifest = bench.measurements.tex_inputs(path)
    evidence = []
    result.update(bench.fingerprint(path / "main.pdf", 120, evidence=evidence))
    result["glyphs"] = startup.glyphs(evidence)
    require(result["passes"] == 1 and len(result["pages"]) == 1, "Unexpected math rerun or page")
    # Hash actual embedded fonts and TeX files. The experiment intentionally changes
    # discovery reads and private Lua cache entries, never the typeset font files.
    used = [manifest["files"][i] for i in manifest["log_fonts"]]
    require(any(f["name"] == "XITSMath-Regular.otf" for f in used), "Missing embedded XITS input")
    result.update(used=used, source_sha256=source_hash, inputs_sha256=bench.measurements.digest(manifest),
                  font_paths=len(set(font_reads)), index_config=decision == "file-only",
                  font_reads=len(font_reads), decision=decision, setup_ms=setup, scan_ms=scanned,
                  fingerprint_ms=fingerprint, materialize_ms=materialize, engine_ms=result["ms"],
                  pdf_ready_ms=ready, verify_ms=elapsed(before), ms=elapsed(t))
    result["including_generic_ms"] = round(result["ms"] + (creation["total_ms"] if phase == "generic" else 0), 3)
    return result, evidence


class NoReduction(ValueError):
    """Correct output but insufficient evidence of reduced discovery work."""


def verify(rows, phase):
    ref, ev = rows["reference"]
    for mode, (row, evidence) in rows.items():
        row["differences"] = bench.compare(ref, row, ev, evidence, row)
        for key in ("source_sha256", "used", "glyphs", "passes", "aux"):
            if row[key] != ref[key]:
                row["differences"].append(key)
        require(not row["differences"], f"{mode} changed PDF or inputs {row['differences']}")
    if phase == "empty" and "on" in rows:
        on = rows["on"][0]
        require(on["decision"] == "file-only", "Missing file-only trial")
        if on["font_reads"] >= ref["font_reads"] or on["font_paths"] >= ref["font_paths"]:
            raise NoReduction("No verified reduction in font discovery")


def assess(rows, phase, entry, smoke, retry):
    try:
        verify(rows, phase)
    except NoReduction as exc:
        if not smoke:
            raise
        # A distro may expose only the fonts actually used through .fls.
        # Reject the trial and check an independent original cold rebuild.
        # Never classify this as reduced work or admit it to a timing series.
        entry["reason"] = str(exc)
        pair = retry()
        entry["fallback"] = pair[0]
        require(not pair[0]["index_config"] and pair[0]["decision"] == "disabled",
                "Fallback unexpectedly changed font lookup")
        verify({"reference": rows["reference"], "fallback": pair}, "empty")
        entry["qualification"] = "full-fallback"
    else:
        entry["qualification"] = ("reduced" if phase == "empty" and "on" in rows else "original-lookup")


def totals(samples):
    data = {}
    for phase in PHASES:
        rows = [group[phase]["rows"] for group in samples]
        data[phase] = summary = {}
        for key in rows[0]:
            values = [r[key] for r in rows]
            summary[key] = bench.summary(values)
            summary[key]["including_generic"] = bench.summary([dict(ms=v["including_generic_ms"]) for v in values])
            summary[key]["before_pdf_validation"] = bench.summary([dict(ms=v["pdf_ready_ms"]) for v in values])
            summary[key]["phases_p50_ms"] = {name: statistics.median(v[name] for v in values)
                for name in ("setup_ms", "scan_ms", "fingerprint_ms", "materialize_ms", "engine_ms",
                             "pdf_ready_ms", "verify_ms")}
            if key != "reference":
                summary[key]["delta"] = bench.measurements.paired_summary((r["reference"], r[key]) for r in rows)
                if len(rows) >= 30:
                    ratios = [r["reference"]["ms"] / r[key]["ms"] for r in rows]
                    rng = random.Random(1)
                    draws = sorted(statistics.median(rng.choices(ratios, k=len(rows))) for _ in range(10000))
                    summary[key]["ratio"] = dict(median=statistics.median(ratios), ci95=[draws[249], draws[9749]])
    return data


def run(args):
    twins = args.twins.resolve()
    paths, record, proof = opt.verify(twins)
    require(proof["optimization"] == ("O0" if args.smoke else "O2"), "Use matched -O2 or --smoke on -O0")
    out = native.destination(args.output)
    report = bench.report_header(paths, 120, "font-discovery")
    report.update(build=record, proof=proof, config_sha256=bench.sha(CONFIG), samples=[], checked=False,
                  runner=native.sha(Path(__file__)), smoke=args.smoke)
    modes = ["reference", "off"] + (["on"] if args.file_only else [])
    orders = list(itertools.permutations(modes))
    try:
        for i in range(args.runs):
            group = {}
            report["samples"].append(group)
            with tempfile.TemporaryDirectory(dir=out) as temp:
                root = Path(temp)
                for j, phase in enumerate(PHASES):
                    if phase == "generic":
                        group["general_cache"] = generic(root / "pool", twins)
                    order = orders[(i + 2*j) % len(orders)]
                    pairs = {}
                    group[phase] = entry = dict(order=order, rows={})
                    for role in order:
                        try:
                            pair = build(root, twins, role, phase, root / "pool/cache", group.get("general_cache"))
                        except (OSError, ValueError, RuntimeError) as error:
                            if role != "on":
                                raise
                            entry["declined"] = type(error).__name__
                            print("File resolver failed", error, flush=True)
                            break
                        pairs[role] = pair
                        entry["rows"][role] = pair[0]
                    if not entry.get("declined"):
                        try:
                            if phase == "empty":
                                print("Recorded font reads and distinct paths",
                                      {m: (r["font_reads"], r["font_paths"]) for m, (r, _) in pairs.items()},
                                      flush=True)
                            def retry():
                                retry_root = root / "original-retry"
                                retry_root.mkdir()
                                return build(retry_root, twins, "reference", "empty", None, None)
                            assess(pairs, phase, entry, args.smoke, retry)
                            print("Discovery qualification", phase, entry["qualification"],
                                  entry.get("reason", ""), flush=True)
                        except ValueError as error:
                            entry["declined"] = str(error)
                    if entry.get("declined"):
                        # Retry only this fixed side-effect-free fixture. Never accept
                        # the retry as an optimization sample or hide a regression.
                        fallback = root / "fallback"
                        launcher = prepare(fallback, twins, "reference")
                        (fallback / "book").mkdir()
                        entry["fallback"] = bench.compile_document(launcher, revision(phase), fallback / "book")
                        raise RuntimeError("Full original retry after " + entry["declined"])
                    page = pairs["reference"][0]["pages"]
                    if phase == "empty":
                        cold = page
                    else:
                        require((page == cold) == (phase == "generic"), "Wrong warm or edited document")
                    print("Font discovery", i + 1, phase, [(m, r["font_reads"], r["ms"])
                          for m, r in entry["rows"].items()], flush=True)
        require(opt.verify(twins)[1:] == (record, proof), "Changed build during sampling")
        report["summary"] = {} if args.smoke else totals(report["samples"])
        report["checked"] = True
    finally:
        bench.save_report(report, out / "index.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--file-only", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    if args.runs < 1 or args.smoke and args.runs != 1:
        parser.error("Use positive counts and only one correctness smoke")
    run(args)
