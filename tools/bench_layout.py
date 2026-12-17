#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Replay fresh and retained LuaLaTeX, #60, a single switch off/on and independent strict delivery."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import re
import tempfile

if __package__:
    from . import lecture_edits as edits, lecture_memory as memory
else:
    import lecture_edits as edits
    import lecture_memory as memory

bp = edits.bp
require, bench = bp.require, bp.bench
BASELINE = "02ef72460e85bdfafd62c26838d10e207d3ed76d3a95ceb133e33cc0e6f8ea46"
MODES = ("retained", "clean", "baseline", "off", "on", "strict")


def history(case, sustained=False):
    if case != "sundial":
        yield from edits.history(case, 30, not sustained and case in ("shuttle", "loom"))
        return
    root = bench.ROOT / "benchmarks/sundial"
    first = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*.tex"))}
    yield "first", first
    yield "unchanged", first
    layout = bp.change(first, "main.tex", r"\parskip}{4pt}", r"\parskip}{8pt}")
    yield "preamble", layout
    main = bp.change(layout, "main.tex", "操场地面平整", "校舍前的草地平整")
    yield "main", main
    path = "survey/yard readings.tex"
    leaf = bp.change(main, path, "b=9.0", "b=9.5")
    leaf = bp.change(leaf, path, "{9.0}{1.5}=7.20", "{9.5}{1.5}=7.60")
    yield "external", leaf
    yield "grow", {**leaf, path: leaf[path] + "\\newpage\n请画出直尺和旗杆各自的相似三角形。\n".encode()}
    yield "shrink", leaf
    yield "undo", layout
    yield "restore", first


def rotate(i):
    # A complete block places every mode in every position and every
    # ordered pair of distinct modes side by side exactly once.
    return tuple(MODES[(i+j) % 6] for j in (0, 1, 5, 2, 4, 3))


def classic_id(data, offset, end):
    """Pinned writer's single classic table, followed immediately by its trailer."""
    table = re.compile(rb"xref\n0 ([1-9]\d{0,9})\n").match(data, offset)
    if not table:
        return None
    size = int(table[1])
    pos = table.end() + size*20
    if pos > end or not re.fullmatch(rb"(?:[0-9]{10} [0-9]{5} [nf] \n)+", data[table.end():pos]):
        return None
    trailer = (rb"trailer\n<< /Size " + table[1] + rb" /Root [0-9]+ 0 R /Info [0-9]+ 0 R "
               rb"/ID \[ <([0-9A-F]{32})> <([0-9A-F]{32})> \] >>")
    return re.compile(trailer).fullmatch(data, pos, end)


def byte_difference(clean, actual):
    """Diagnose the pinned writer's xref stream or trailer. Never alter PDF validation."""
    if actual == clean:
        return "identical"
    start = re.search(rb"\nstartxref\n([0-9]{1,12})\n%%EOF\s*\Z", clean)
    if start and len(actual) == len(clean):
        offset = int(start[1])
        match = re.compile(rb"\d+ 0 obj\n<< /Type /XRef [^<>\n]* /ID \[ "
                           rb"<([0-9A-F]{32})> <([0-9A-F]{32})> \]").match(clean, offset)
        if not match:
            match = classic_id(clean, offset, start.start())
        if match and all(re.fullmatch(rb"[0-9A-F]{32}", actual[s:e]) for s, e in match.regs[1:]):
            a, b = match.span(1)
            c, d = match.span(2)
            if clean[:a] == actual[:a] and clean[b:c] == actual[b:c] and clean[d:] == actual[d:]:
                return "xref-id-only"
    return "other"


def phases(row):
    """Only wall intervals with no overlap. Post-pass observation runs during inspection."""
    times = row.get("calls")
    passes = [s["ms"] for s in times] if times is not None else row["passes_ms"]
    parts = dict(first=passes[0] if passes else 0, extra=sum(passes[1:]))
    for k in ("guard", "discard", "inspect", "setup", "publish"):
        parts[k] = row.get(k+"_ms", 0)
    parts["other"] = row["ms"]-sum(parts.values())
    require(parts["other"] >= -.01, "Overlapping phase charges")
    return {k: round(t, 3) for k, t in parts.items()}


def summarize(report):
    rows = report["rows"]
    report["totals"] = {}
    for k in report["modes"]:
        builds = [item["builds"][k] for item in rows]
        report["totals"][k] = dict(
            ms=round(sum(b["ms"] for b in builds) + report["exit_ms"].get(k, 0), 3),
            passes=sum(len(b["calls"]) if "calls" in b else b["passes"] for b in builds),
            parts_ms={f: round(sum(b["parts_ms"][f] for b in builds), 3) for f in builds[0]["parts_ms"]},
            same_bytes=sum(b["pdf_sha256"] == item["builds"]["clean"]["pdf_sha256"]
                           for b, item in zip(builds, rows)))
    if report["diagnose"] or report["memory"]:
        return
    report["groups"] = {}
    for label in dict.fromkeys(item["label"] for item in rows):
        group = [item["builds"] for item in rows if item["label"] == label]
        data = report["groups"][label] = {k: bench.summary([r[k] for r in group]) for k in MODES}
        for base in MODES[:4]:
            pairs = [(r[base], r["on"]) for r in group]
            data[base+"_minus_on"] = bench.measurements.paired_summary(pairs)
            data[base+"_over_on"] = bp.daily.bench_experiment.ratio(pairs)
            data[base+"_slower"] = sum(a["ms"] > b["ms"] for a, b in pairs)


def run(args):
    base, current, ref, cand, engines, build, record = bp.setup(args, BASELINE)
    source = base / "draft with spaces"
    modes = MODES[:3] if args.diagnose else MODES
    clients, monitors = {}, []
    for k in modes[2:]:
        strict = k == "strict"
        client = clients[k] = bp.ed.Client(args.baseline.resolve() if k == "baseline" else current,
            source, base / k, not strict, not strict, strict=strict, env=ref if strict else cand,
            engine=None if strict else args.engine.resolve())
        if not strict:
            client.cmd.append("--parallel-lookups")
        if k == "on":
            client.cmd.append("--layout-aux")
        if args.diagnose:
            client.cmd[2] = Path(__file__).with_name("trace_cold.py").resolve()
            client.env = dict(client.env, NOVATEX_PROBE_LOG=str(base / "unused.log"))
    steps = list(history(args.case, args.sustained))
    original_steps = len(steps)
    if args.diagnose:
        steps.extend([("unchanged", steps[-1][1]), ("undo", steps[0][1])])
    identify = bp.daily.bench_edits.identify
    plan = [(label, identify(files)["revision"]) for label, files in steps]
    report = dict(checked=False, case=args.case, sustained=args.sustained, trial=args.trial, memory=args.memory,
                  modes=modes, diagnose=args.diagnose,
                  plan=bench.measurements.digest(plan), rows=[], exit_ms={}, host=bench.measurements.host(),
                  upstream=build["upstream"]["commit"], optimization=build["optimization"],
                  reference=build["binaries"]["reference"]["sha256"], engine=record["binary"]["sha256"],
                  fmt=build["format_sha256"], cli=bp.native.sha(current), baseline=BASELINE)
    counts = Counter()
    offsets = {}
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            for i, (label, files) in enumerate(steps):
                # Vary each phase across independent sessions, balance each sustained class separately.
                offset = counts[label] + offsets.setdefault(label, i)
                order = [k for k in rotate(offset + (args.trial-1)*2) if k in modes]
                counts[label] += 1
                builds, paths = {}, {}
                item = dict(label=label, order=order, builds=builds, **identify(files))
                report["rows"].append(item)
                revision = bench.measurements.digest(sorted(item["source_sha256"].items()))
                bp.st.stage(source, files)
                bp.st.stage(base / "retained", files)
                with tempfile.TemporaryDirectory(dir=base, prefix="fresh-") as fresh:
                    bp.st.stage(Path(fresh), files)
                    for k in order:
                        binary = args.twins / "bin/luahbtex" if k == "strict" else args.engine / "bin/novatex"
                        observer = memory.Memory(binary) if args.memory else False
                        if k in clients:
                            client = clients[k]
                            row, path = client.request(pool, i+1, label, monitor=observer)
                            require(row["revision"] == revision, "Wrong CLI revision")
                            if k == "strict":
                                require({call["stage"] for call in row["calls"]} == {"clean", "full"}
                                        and row["mode"] == "full", "Missing independent delivery build")
                            elif args.case in ("holdout", "canopy"):
                                require(row["decision"] == "cold" and row["calls"] and
                                        row["engine_session"]["reason"] == "unsupported-profile" and
                                        (k != "on" or row["layout_aux"] == "unsupported") and
                                        "main.events" in row["generated"], "Unsafe replay of a writing project")
                            if args.diagnose:
                                passes = row["profile"]["ordinary_passes"]
                                require(len(passes) == len(row["calls"]) and
                                        passes[-1]["events"] == row["generated"]["main.events"],
                                        "Missing cold pass or changed output")
                            if observer and client.process:
                                observer.sample(client.process)
                                row["idle"] = observer.samples[-1]
                        else:
                            folder = Path(fresh) if k == "clean" else base / k
                            launch = engines["reference"]
                            row, path = (memory.retained(pool, bp.ed, launch, folder, files, observer)
                                         if observer else bp.ed.original(launch, folder, files))
                        if observer:
                            row["memory"] = observer.report()
                            monitors.append((observer, row["memory"]))
                        row["parts_ms"] = phases(row)
                        builds[k], paths[k] = row, path
                    last = (9 if label == "grow" else 8) if args.case == "shuttle" else None
                    diff = item["differences"] = bp.compare(builds, paths, reference="clean", last_page=last)
                    require(not any(diff.values()), str(diff))
                    clean_pdf = paths["clean"].read_bytes()
                    for k, path in paths.items():
                        data = path.read_bytes()
                        require(hashlib.sha256(data).hexdigest() == builds[k]["pdf_sha256"], "Changed PDF")
                        builds[k]["byte_comparison"] = byte_difference(clean_pdf, data)
                    if label in edits.EDITS:
                        prev = report["rows"][-2]["builds"]["clean"]
                        require(prev["visual_sha256"] != builds["clean"]["visual_sha256"]
                                and all(b["passes_ms"] for b in builds.values()), "No visible typeset edit")
                    if args.case == "sundial":
                        pages = 4 if label == "grow" else 3
                        require(builds["clean"]["pages"] == pages and
                                (r"\newlabel{bounds}{{3}{" + str(pages) + "}").encode() in
                                (Path(fresh) / "main.aux").read_bytes(), "Lost page change")
                    observed = builds["baseline" if args.diagnose else "on"]
                    print(i, label, [round(builds[k]["ms"]) for k in modes],
                          [len(builds[k].get("calls", builds[k]["passes_ms"])) for k in modes],
                          observed.get("layout_aux"), observed.get("reason"), flush=True)
        for k, client in clients.items():
            report["exit_ms"][k] = client.close()
        for observer, stats in monitors:
            stats["released"] = observer.released()
        require(bp.native.sha(args.baseline) == BASELINE and bp.native.sha(current) == report["cli"] and
                bp.session.engines(args.twins.resolve(), args.engine.resolve()) == (engines, build, record),
                "Tool or engine changed")
        require(plan == [(r["label"], r["revision"]) for r in report["rows"]] and
                plan[:original_steps] ==
                [(label, identify(files)["revision"]) for label, files in history(args.case, args.sustained)],
                "Fixture history changed")
        summarize(report)
        report["checked"] = True
        print({k: (v["ms"], v["passes"]) for k, v in report["totals"].items()}, flush=True)
    finally:
        bench.save_report(report, base / "comparison.json")
        for client in clients.values():
            client.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for option in ("twins", "engine", "baseline", "output"):
        cli.add_argument("--"+option, type=Path, required=True)
    cli.add_argument("--case", choices=(*edits.CASES, "sundial"), required=True)
    cli.add_argument("--trial", type=int, choices=(1, 2, 3), default=1)
    cli.add_argument("--sustained", action="store_true", help="full 30 cycles of shuttle or loom")
    probe = cli.add_mutually_exclusive_group()
    probe.add_argument("--memory", action="store_true", help="Linux smaps replay outside the timed trials")
    probe.add_argument("--diagnose", action="store_true", help="separate #60 pass and output observations")
    args = cli.parse_args()
    if args.sustained and args.case not in ("shuttle", "loom"):
        cli.error("Only shuttle and loom have both short and sustained histories")
    if args.diagnose and args.case not in ("holdout", "canopy"):
        cli.error("Cold diagnosis only supports the two original writing histories")
    run(args)
