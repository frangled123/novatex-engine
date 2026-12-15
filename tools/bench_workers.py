#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""A bounded proof per edit in a real browser. Only the public survey is supported."""

import argparse
import math
from pathlib import Path
import re
import subprocess
import sys

if __package__:
    from . import check_wasm as w
else:
    import check_wasm as w

bench, require = w.bench, w.require
FONT = "XITSMath-Regular.otf"
READINGS = (64, 71, 64, 71, 53, 36, 82, 57, 66, 79)


def plan(steps, rotate):
    index = 0
    for project, count in (("Brook", steps // 2), ("Inlet", steps - steps // 2)):
        source = (w.FIXTURE / "survey.tex").read_text()
        if project == "Inlet":
            source = source.replace("dashed,teal", "dotted,red").replace("(6,82)", "(6,59)")
        yield dict(kind="open")
        age = 0
        for n in range(count + 1):
            level = READINGS[n % len(READINGS)]
            station = "\\def\\station{" + project + "}\\def\\level{" + str(level) + "}\n"
            if project == "Brook" and n == max(1, count // 2):
                original = {"station.tex": (w.FIXTURE / "station.tex").read_bytes()}
                yield dict(kind="cancel", source=source, station=w.variants(original)["cancel"])
                yield dict(kind="open")
                age = 0
            elif rotate and age >= rotate:
                yield dict(kind="rotate")
                yield dict(kind="open")
                age = 0
            yield dict(kind="run", source=source, station=station, index=index, project=project,
                       level=level, seed=n == 0)
            index += 1
            age += 1
        yield dict(kind="switch" if project == "Brook" else "end")


def safari_plan(steps=100):
    """Reviewer trace from #47. Neither cancellation nor simulated project switching."""
    source = (w.FIXTURE / "survey.tex").read_text()
    yield dict(kind="open")
    levels = [64]
    for i in range(20):
        a, b, c = (11 + ((3*i+j)*37) % 79 for j in range(3))
        levels.extend([a, b, c, b, c])
    for i, value in enumerate(levels[:steps+1]):
        station = "\\def\\station{Brook}\\def\\level{" + str(value) + "}\n"
        yield dict(kind="run", index=i, seed=i == 0, source=source, station=station, level=value, project="Brook")
    yield dict(kind="end")


def adaptive_plan(schedule, rows, limit):
    """Reconstruct the client rule independently, including the minimum lifetime."""
    runs = iter(row for row in rows if row["kind"] == "run")
    age = 0
    gap = 0
    for task in schedule:
        if task["kind"] == "open":
            age = 0
        if task["kind"] == "run":
            if age >= 4 and gap >= limit:
                yield dict(kind="slow")
                yield dict(kind="open")
                age = 0
            row = next(runs, None)
            require(row is not None, "Missing decision evidence")
            gap = row["gap_ms"]
            age += 1
        yield task


def native_runs(root, launcher, schedule, base):
    """Identical revisions have one native oracle per invocation, never a cached browser result."""
    refs = {row["revision"]: row for row in base.values()}
    directory = root / "native"
    directory.mkdir()
    for item in schedule:
        if item["kind"] != "run":
            continue
        sources = {"main.tex": item["source"].encode(), "station.tex": item["station"].encode()}
        info = w.bench_edits.identify(sources)
        key = item["revision"] = info["revision"]
        if key in refs:
            continue
        folder = directory / str(item["index"])
        folder.mkdir()
        for name, data in sources.items():
            (folder / name).write_bytes(data)
        samples = []
        result = bench.measurements.timed_process([launcher, "--utc", *w.ARGS[2:]], folder,
                                                  dict(bench.ENV, max_print_line="1024"), samples)
        row = w.inspect(folder, "run", result.returncode, (folder / "main.log").read_text(),
                        article=True, survey=True, reading=item["level"], station=item["project"])
        refs[key] = dict(row, process=samples[0], **info)
    require(len({r["pdf_sha256"] for r in refs.values()}) == len(refs), "Identical revision outputs")
    return refs


def statistics(rows):
    def summary(key, group):
        return bench.summary([dict(ms=r[key]) for r in group]) if group else None

    result = {key: summary(key, rows) for key in (
        "elapsed_ms", "init_ms", "allocation_ms", "stage_ms", "memfs_ms", "project_ms", "engine_ms",
        "gap_ms", "post_engine_ms", "format_digest_ms", "proof_ms", "extract_ms", "outside_worker_ms",
        "digest_ms", "request_ms")}
    for key in ("cold", "warm"):
        result[key] = summary("elapsed_ms", [r for r in rows if r["first_in_worker"] == (key == "cold")])
    for key in ("initial", "edits"):
        group = [r for r in rows if r["seed"] == (key == "initial")]
        result[key] = {field: summary(field, group) for field in
                       ("request_ms", "elapsed_ms", "queue_ms", "reply_ms", "handler_ms", "engine_ms",
                        "digest_resume_ms", "format_digest_ms", "digest_ms", "gap_ms", "without_idle_ms")}
        result[key]["slow_indices"] = [r["index"] for r in group if r["gap_ms"] >= 500]
    result["largest_gaps"] = sorted(range(len(rows)), key=lambda i: -rows[i]["gap_ms"])[:5]
    return result


def sample(rss, start, end):
    if "config_ms" not in rss:
        return []
    return [s["rss_sum_kib"] for s in rss["samples"] if s["status"] == "observed"
            and start <= s["ms"] - rss["config_ms"] <= end]


def verify_clock(row, previous):
    require(all(math.isfinite(row[k]) for k in (
        "queue_ms", "reply_ms", "handler_ms", "request_ms", "checked_ms", "digest_ms", "digest_resume_ms",
        "digest_submit_ms", "sent", "enter", "post")), "Missing timing evidence")
    # Absolute origins across globals may have different precision.
    require(min(row["queue_ms"], row["reply_ms"]) >= -5 and row["handler_ms"] >= 0
            and abs(row["queue_ms"] - row["enter"] + row["sent"]) < .1
            and abs(row["handler_ms"] - row["post"] + row["enter"]) < .1
            and abs(row["elapsed_ms"] - row["handler_ms"] - row["queue_ms"] - row["reply_ms"]) < .1
            and abs(row["format_digest_ms"] - row["digest_resume_ms"] - row["digest_submit_ms"]) < .1
            and abs(row["request_ms"] - row["checked_ms"] + previous) < .1
            and row["request_ms"] + .1 >= row["elapsed_ms"] + row["digest_ms"],
            "Incomplete client or Worker timing")


def verify(data, assets, schedule, refs, mib, reuse, *, formats=False, faults=False, rotate_gap=0):
    if rotate_gap:
        schedule = list(adaptive_plan(schedule, data["rows"], rotate_gap))
    workers = sum(t["kind"] == "open" for t in schedule)
    require(len(data["loads"]) == len(data["stops"]) == workers == data["requests"]["worker.js"],
            "Missing Worker retirement")
    recovery = any(t["kind"] == "cancel" for t in schedule)
    require(all(data["requests"].get(n) == 1 + int(recovery and n == FONT) for n in assets),
            "Unexpected asset downloads")
    require([r["kind"] for r in data["rows"]] ==
            ["format" if t["kind"] == "open" else t["kind"] for t in schedule
             if t["kind"] in {"open", "run", "cancel"}], "Incomplete session")
    require([r["reason"] for r in data["stops"]] ==
            [t["kind"] for t in schedule if t["kind"] not in {"open", "run"}], "Wrong rotation")
    rss = data["process_rss"]
    for i, stop in enumerate(data["stops"], 1):
        require(stop["worker"] == i and stop["start_ms"] <= stop["stopped_ms"] <= stop["end_ms"],
                "Missing idle window")
        before = sample(rss, stop["start_ms"] - 500, stop["start_ms"])
        after = sample(rss, stop["stopped_ms"], stop["end_ms"])
        stop.update(before_kib=before[-1] if before else None, idle_min_kib=min(after, default=None),
                    idle_last_kib=after[-1] if after else None)
    edits = []
    items = iter(data["rows"])
    worker = 0
    size = sum(map(len, assets.values()))
    damaged = False
    previous = 0
    saved = None
    attempts = 0
    decisions = []
    idle = 0
    for task in schedule:
        kind = task["kind"]
        if kind == "switch":
            saved = None
        if kind in ("rotate", "slow", "cancel", "switch"):
            stop = data["stops"][worker-1]
            idle += stop["end_ms"] - stop["stopped_ms"]
        if kind not in ("open", "run", "cancel"):
            continue
        row = next(items)
        if kind == "open":
            load = data["loads"][worker]
            expected = (0, size, 0) if not worker else (
                (len(assets)-1, len(assets[FONT]), 1) if damaged else (len(assets), 0, 0))
            require((load["hits"], load["downloaded"], load["repaired"]) == expected,
                    f"Unexpected load {worker+1}. {w.browser_host.CACHE_HINT}")
            require(load["resource_bytes"] == size and load["compilations"] == int(reuse)
                    and (load["module_ms"] is not None) == reuse, "Wrong module or resource budget")
            worker += 1
            seq, damaged = 0, False
            fmt = row["format_sha256"]
            require(re.fullmatch("[a-f0-9]{64}", fmt) and row["format_bytes"] > 0
                    and not row["pdf_bytes"], "Failed to prepare a fresh format")
            setup = load["elapsed_ms"] + row["elapsed_ms"]
            fresh = True
            if formats:
                require(load["formatKey"] == row["format_key"]
                        and re.fullmatch("[a-f0-9]{64}", row["format_key"]), "Missing format identity")
                decision = "fresh"
                if saved is not None:
                    attempts += 1
                    decision = ({1: "damaged", 2: "context-changed"}.get(attempts, "restored")
                                if faults else "restored")
                require(row["format_decision"] == decision, "Unexpected format decision")
                decisions.append(decision)
                if decision == "restored":
                    require(saved == (row["format_key"], fmt, row["format_bytes"]) and row["instance"] == 0
                            and row["worker"] == worker and not row.get("engine_ms"), "Wrong format reuse")
                    continue
                saved = (row["format_key"], fmt, row["format_bytes"])
        require(row["worker"] == worker, "Wrong project handoff")
        if kind == "cancel":
            require(row["running"] and row["cancelled"] and not row.get("sha256"), "Cancellation failed")
            damaged = True
            continue
        seq += 1
        require(row["code"] == 0 and row["instance"] == seq and row["from_module"] is reuse
                and row["growth_refused"] and row["memory_bytes"] == mib * 1024**2
                and row["copy_bytes"] == 0 and row["format_sha256"] == fmt
                and row["entries"] == len(assets) - 2 + (3 if kind == "run" else 0),
                "Missing format, instance or isolation evidence")
        require(all(math.isfinite(row[k]) and row[k] >= 0 for k in
                    ("elapsed_ms", "init_ms", "stage_ms", "engine_ms", "format_digest_ms", "post_engine_ms"))
                and abs(row["gap_ms"] - row["outside_worker_ms"] - row["post_engine_ms"]) < 1,
                "Unaccounted elapsed time")
        values = sample(rss, row["end_ms"] - row["elapsed_ms"], row["end_ms"])
        row.update(sampled_max_kib=max(values, default=None), sampled_end_kib=values[-1] if values else None)
        if kind == "run":
            verify_clock(row, previous)
            require(row["request_ms"] + 1 >= setup + row["elapsed_ms"] + row["digest_ms"],
                    "Unaccounted format or client time")
            previous = row["checked_ms"]
            ref = refs[task["revision"]]
            require(task["index"] == row["index"] and row["pdf_bytes"] > 0 and
                    row["sha256"] == ref["pdf_sha256"], f"Native PDF mismatch at {task['index']}")
            row.update(project=task["project"], seed=task["seed"], revision=task["revision"],
                       without_idle_ms=row["request_ms"]-idle, first_in_worker=fresh, same_bytes=True)
            setup = idle = 0
            fresh = False
            edits.append(row)
    if faults:
        require({"restored", "damaged", "context-changed"} <= set(decisions), "Incomplete format controls")
    prepared = [r for r in data["rows"] if r["kind"] == "format"]
    return dict(statistics(edits), formats=decisions,
                format_create_ms=[r["elapsed_ms"] for r in prepared if r.get("format_decision") != "restored"],
                format_reuse_ms=[r["elapsed_ms"] for r in prepared if r.get("format_decision") == "restored"])


def run(args):
    twins = args.twins.resolve()
    launchers, baseline = w.check_twins.verify_install(twins)
    build, programs = w.validate_build(args.wasm.resolve())
    root = w.native.destination(args.output)
    prefix = "compact" if args.mib == 320 else "survey"
    mac = w.mactex.installation() if sys.platform == "darwin" else None
    files = w.inputs(mac)
    refs, assets = w.article_case(root / "initial", twins, launchers["reference"], files,
                                 w.variants(files), survey=True, mac_root=mac)
    for key in ("main.tex", "station.tex"):
        del assets[key]
    assets.update({"engine." + ext: programs[prefix + "." + ext] for ext in ("js", "wasm")})
    schedule = list(safari_plan() if args.safari_trace else plan(args.steps, args.rotate))
    native = native_runs(root, launchers["reference"], schedule, refs)
    for task in schedule:
        if task["kind"] == "run":
            record = f"{task['index']}/{task['revision']}/{native[task['revision']]['pdf_sha256']}"
            task["proof"] = bench.sha(record.encode())
    manifest = {name: bench.sha(data) for name, data in assets.items()}
    config = dict(plan=schedule, manifest=manifest, args=w.ARTICLE_ARGS, formatArgs=["--utc", *w.native.FORMAT_ARGS],
                  surveyMiB=args.mib, reuseModule=args.reuse_module, keepFormat=args.reuse_format,
                  rotateGap=args.rotate_gap, faults=args.format_faults)
    report = bench.report_header(launchers, 120, "worker-series")
    report.update(checked=False, baseline=baseline, build=build, steps=args.steps, rotate=args.rotate,
                  mib=args.mib, reuse=args.reuse_module, resources=manifest, reference=native, browsers={})
    for p in [Path(__file__), Path(w.__file__), Path(w.browser_host.__file__), Path(w.browser_host.live_rss.__file__),
              w.browser_host.SCRIPTS / "client.js", w.browser_host.SCRIPTS / "worker.js"]:
        report["runner_sha256"][p.name] = w.native.sha(p)
    print("Native revisions", len(native), "edits", args.steps, flush=True)
    config["buildKey"] = bench.measurements.digest([build, manifest, report["runner_sha256"]])
    report.update(build_key=config["buildKey"], safari_trace=args.safari_trace, steps=100 if args.safari_trace
                  else args.steps, reuse_format=args.reuse_format, faults=args.format_faults, rotate_gap=args.rotate_gap)
    content = w.browser_host.resources(assets, config)
    try:
        for name in ("chromium", "firefox", "safari"):
            program = getattr(args, name)
            if not program:
                report["browsers"][name] = dict(status="not-requested")
                continue
            folder = root / name
            folder.mkdir()
            binary = None if name == "safari" else bench.executable(program)
            version = (subprocess.check_output([binary, "--version"], text=True, timeout=15).strip()
                       if binary else w.browser_host.safari_version())
            item = report["browsers"][name] = dict(status="failed", version=version)
            print("Browser session", name, version, flush=True)
            data = item["result"] = w.browser_host.exercise(folder, name, binary, content,
                                                            session_timeout=600 + 20 * args.steps)
            item["summary"] = verify(data, assets, schedule, native, args.mib, args.reuse_module,
                                     formats=args.reuse_format, faults=args.format_faults,
                                     rotate_gap=args.rotate_gap)
            item["status"] = "passed"
            print("Checked worker session", name, args.steps, "edits plus one seed" if args.safari_trace
                  else "edits plus two seeds",
                  len(data["loads"]), "Workers", item["summary"], flush=True)
            bench.save_report(item, folder / "evidence.json")
        w.check_twins.verify_install(twins)
        report["checked"] = True
    finally:
        bench.save_report(report, root / "series.json")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--twins", type=Path, default=Path("out/twins"))
    cli.add_argument("--wasm", type=Path, default=Path("out/wasm"))
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--chromium")
    cli.add_argument("--firefox")
    cli.add_argument("--safari", action="store_true")
    cli.add_argument("--reuse-module", action="store_true")
    cli.add_argument("--reuse-format", action="store_true", help="retain only a bound public format in this tab")
    cli.add_argument("--format-faults", action="store_true", help="corrupt a copy and change the identity")
    cli.add_argument("--safari-trace", action="store_true", help="100 edits of the reviewer survey on one Worker")
    cli.add_argument("--rotate-gap", type=int, default=0, help="rotate on a gap in ms after at least four edits")
    cli.add_argument("--mib", type=int, choices=(320, 512), default=320)
    cli.add_argument("--steps", type=int, default=6)
    cli.add_argument("--rotate", type=int, default=0)
    opts = cli.parse_args()
    if opts.safari_trace:
        if opts.rotate or opts.rotate_gap or opts.format_faults:
            cli.error("The reviewer trace uses one Worker")
        opts.steps = 100
    if opts.rotate_gap < 0 or (opts.rotate_gap and opts.rotate):
        cli.error("Choose a non-negative gap or a fixed lifetime")
    if opts.format_faults and not (opts.reuse_format and opts.rotate == 2):
        cli.error("Use --format-faults with --reuse-format --rotate 2")
    if not 6 <= opts.steps <= 120 or opts.rotate < 0 or opts.rotate == 1:
        cli.error("Use 6..120 edits and 0 or at least 2 runs per Worker")
    if not (opts.chromium or opts.firefox or opts.safari) or (opts.safari and sys.platform != "darwin"):
        cli.error("Choose at least one local browser, Safari requires macOS")
    run(opts)
