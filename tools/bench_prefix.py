#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Serial, matched-source timing of retained TeX, three installed previews and strict delivery."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys

if __package__:
    from . import bench_editor as ed, session, novatex_cli
else:
    import bench_editor as ed
    import session
    import novatex_cli

st, daily, bench, require = ed.st, ed.daily, ed.bench, ed.require
native = daily.build_twins
BASELINE = "830bdbab766b00d8ad7ce5f28f79a733d69d8a7567583ec2004c6e69cba55bb9"
MODES = ("retained", "baseline", "off", "current", "strict")


def change(files, path, old, new):
    data = files[path]
    require(data.count(old.encode()) == 1, "Ambiguous revision")
    return {**files, path: data.replace(old.encode(), new.encode())}


def revision(case, main, leaf):
    if case == "echo":
        data = st.echo(20 + leaf)
        distance = (10 + main) * 17
        sentence = fr"若时间差为 \({10+main}\) 毫秒，距离为 \({distance/100:.2f}\) 米。"
        return change(data, "main.tex", "声音往返一次", sentence + "声音往返一次")
    root = bench.ROOT / "benchmarks/grid"
    data = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*.tex")}
    data = change(data, "main.tex", r"\(31\) 格，表示 \(124\)", fr"\({31+main}\) 格，表示 \({4*(31+main)}\)")
    data = change(data, "work/count.tex", r"\(42\)", fr"\({42+leaf}\)")
    return change(data, "work/count.tex", "=816", f"={816+16*leaf}")


def history(case, runs):
    if case == "session":
        # Three-page article. Keep the input names fixed except in the fault suite.
        yield "first", st.project(20)
        yield "edit", st.project(21)
        yield "unchanged", st.project(21)
        yield "grow", st.project(22, grow=True)
        yield "undo", st.project(21)
    elif case in ("canopy", "holdout"):
        yield from ed.history(case, 1)
    else:
        initial = revision(case, 0, 0)
        yield "first", initial
        yield "unchanged", initial
        for i in range(1, runs+1):
            yield "main", revision(case, i, i-1)
            yield "external", revision(case, i, i)
        yield "unchanged", revision(case, runs, runs)
        yield "undo", initial
        begin = r"\begin{document}"
        yield "preamble", change(initial, "main.tex", begin, r"\setlength{\parindent}{3em}" + "\n" + begin)


def rotate(index):
    modes = MODES if index % 10 < 5 else MODES[::-1]
    n = index % len(modes)
    return modes[n:] + modes[:n]


def tool_env(base, key, launcher):
    directory = base / ("bin-" + key)
    directory.mkdir()
    (directory / "lualatex").symlink_to(launcher)
    return dict(bench.ENV, PATH=str(directory) + os.pathsep + bench.ENV["PATH"])


def compare(builds, paths, *, last_page=None, reference="retained"):
    proofs = {}
    for key, path in paths.items():
        row = builds[key]
        proof = dict(daily.check_pdf(path), aux=row["aux"], generated=row["generated"], warnings=row["warnings"])
        proofs[key] = proof
        row["pdf_sha256"] = proof["pdf_sha256"]
        row["pages"] = len(proof["pages"])
        row["evidence_sha256"] = bench.measurements.digest(proof)
        row["visual_sha256"] = bench.measurements.digest([p["pixels"] for p in proof["pages"]])
    ref = proofs[reference]
    if last_page is not None:
        first = "".join(ref["pages"][0]["words"])
        label = (r"\newlabel{last}{{8}{" + str(last_page) + "}").encode()
        require(len(ref["pages"]) == last_page and f"末页即第{last_page}页" in first
                and label in paths[reference].with_suffix(".aux").read_bytes(),
                "The page reference on the first page did not propagate")
    return {key: bench.differences(ref, proof) +
            [field for field in ("glyphs", "generated", "warnings") if ref[field] != proof[field]]
            for key, proof in proofs.items() if key != reference}


def summarize(report):
    rows = report["rows"]
    report["totals_ms"] = {k: round(report["exit_ms"].get(k, 0) + sum(r["builds"][k]["ms"]
                           for r in rows), 3) for k in MODES}
    report["break_even"] = {}
    # Charge cold, setup (inside the first edit), all real edits and shutdown.
    # Exclude unchanged hits, undo and the independent invalidation trial.
    edits = ("main", "external")
    if report.get("case") == "shuttle":
        edits = ("main", "middle", "external")
    if "plan" in report and report["case"] in ("holdout", "canopy"):
        edits = ("preamble", "early", "middle", "late", "external")
    sequence = [r["builds"] for r in rows if r["label"] in ("first", "edit", *edits)]
    for base in ("retained", "baseline", "off"):
        net = report["exit_ms"].get(base, 0) - report["exit_ms"]["current"]
        savings = []
        for row in sequence:
            net += row[base]["ms"] - row["current"]["ms"]
            savings.append(round(net, 3))
        report["break_even"][base] = dict(savings_ms=savings,
            sustained_after_edits=next((n for n in range(1, len(savings)) if min(savings[n:]) > 0), None))
    aggregate = "edits" if "plan" in report else "both"
    for label in dict.fromkeys([r["label"] for r in rows] + [aggregate]):
        group = [r["builds"] for r in rows if r["label"] == label
                 or (label == aggregate and r["label"] in edits)]
        if not group:
            continue
        data = report.setdefault("groups", {})[label] = {k: bench.summary([r[k] for r in group]) for k in MODES}
        data["decisions"] = dict(Counter(r["current"]["engine_session"]["decision"] for r in group))
        for part in ("prepare_ms", "resume_ms"):
            times = [dict(ms=r["current"]["engine_session"][part]) for r in group
                     if r["current"]["engine_session"].get(part)]
            if times:
                data[part] = bench.summary(times)
        for base in ("retained", "baseline", "off"):
            pairs = [(r[base], r["current"]) for r in group]
            data[base + "_over_current"] = daily.bench_experiment.ratio(pairs)
            data[base + "_minus_current"] = bench.measurements.paired_summary(pairs)
            data[base + "_slower_than_current"] = sum(a["ms"] > b["ms"] for a, b in pairs)


def setup(args, baseline):
    require(sys.platform == "linux" and native.sha(args.baseline) == baseline, "Expected Linux and pinned archive")
    twins, engine = args.twins.resolve(), args.engine.resolve()
    launchers, build, record = session.engines(twins, engine)
    settings, configs = native.runtime(twins, create=False)
    require(settings == record["inline"]["settings"] and configs == build["texmf_cnf_sha256"]
            and record["recipe"][0] == build["recipe"][0], "Different runtime or optimization")
    for name in novatex_cli.DISABLE:
        bench.ENV.pop(name, None)
    bench.ENV.update(settings)
    base = native.destination(args.output)
    prefix = base / "install"
    daily.package_preview.manage("install", prefix)
    current = prefix / daily.package_preview.PROGRAM
    reference = tool_env(base, "original", launchers["reference"])
    candidate = tool_env(base, "candidate", launchers["candidate"])
    return base, current, reference, candidate, launchers, build, record


def run(args):
    twins, engine = args.twins.resolve(), args.engine.resolve()
    baseline, series = BASELINE, history(args.case, args.runs)
    if args.lecture:
        if __package__:
            from . import lecture_edits as edits
        else:
            import lecture_edits as edits
        baseline = edits.BASELINE
        series = edits.history(args.case, args.runs, args.short)
    base, current, reference, candidate, launchers, build, record = setup(args, baseline)
    source = base / "input"
    clients = {}
    for k in MODES[1:]:
        session_mode = k != "strict"
        preview = session_mode and (args.lecture or k != "baseline")
        clients[k] = ed.Client(args.baseline.resolve() if k == "baseline" else current, source, base / k,
                               session_mode, session_mode, env=candidate if preview else reference,
                               strict=not session_mode, engine=engine if k == "current" or
                               (args.lecture and session_mode) else None)
    report = dict(checked=False, rows=[], case=args.case, baseline=baseline, exit_ms={}, cli=native.sha(current),
                  upstream=build["upstream"]["commit"], optimization=build.get("optimization", "O0"),
                  fmt=build["format_sha256"], original=build["binaries"]["reference"]["sha256"],
                  candidate=record["binary"]["sha256"], host=bench.measurements.host(),
                  rss="retained: maximum engine HWM, CLI: sampled 50 ms tree sum (shared pages repeated)")
    if args.lecture:
        clients["current"].cmd.append("--parallel-lookups")
        report.update(plan=edits.plan(args.case, args.runs, args.short), short=args.short,
                      rss="No sampler in timing runs. See profile_lecture.py for separate rollups.")
    counts = Counter()
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            for i, (label, files) in enumerate(series):
                offset = 2 if label == "external" else int(label == "middle" and args.lecture)
                order = rotate(counts[label] + offset)
                counts[label] += 1
                item = dict(label=label, order=order, builds={}, **daily.bench_edits.identify(files))
                report["rows"].append(item)
                revision_hash = bench.measurements.digest(sorted(item["source_sha256"].items()))
                st.stage(source, files)
                st.stage(base / "retained", files)
                paths = {}
                for key in order:
                    if key == "retained":
                        row, path = ed.original(launchers["reference"], base / key, files)
                    else:
                        row, path = clients[key].request(pool, i+1, label, monitor=not args.lecture)
                        require(row["revision"] == revision_hash, "Wrong CLI revision")
                    item["builds"][key] = row
                    paths[key] = path
                expected = (9 if label == "grow" else 8) if args.case == "shuttle" else None
                diff = item["differences"] = compare(item["builds"], paths, last_page=expected)
                require(not any(diff.values()), str(diff))
                if label in ("main", "external") or (args.lecture and label == "middle"):
                    prior = report["rows"][-2]["builds"]["retained"]
                    require(prior["visual_sha256"] != item["builds"]["retained"]["visual_sha256"]
                            and all(row["passes_ms"] for row in item["builds"].values()),
                            "Real edit produced no visible change or no typesetting")
                print(i, label, [item["builds"][k]["ms"] for k in MODES],
                      item["builds"]["current"]["engine_session"], flush=True)
        for k, client in clients.items():
            report["exit_ms"][k] = client.close()
        if args.lecture:
            actual = [(r["label"], r["revision"]) for r in report["rows"]]
            require(bench.measurements.digest(actual) == report["plan"], "Edit trajectory changed")
        require(native.sha(args.baseline) == baseline and native.sha(current) == report["cli"]
                and session.engines(twins, engine) == (launchers, build, record), "Installation changed")
        summarize(report)
        report["checked"] = True
        print(report["totals_ms"], flush=True)
    finally:
        bench.save_report(report, base / "comparison.json")
        for client in clients.values():
            client.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--baseline", required=True, type=Path)
    cli.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    cli.add_argument("--engine", type=Path, default=native.ROOT / "out/session")
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--case", choices=("echo", "grid", "session", "canopy", "holdout", "shuttle", "loom"),
                     required=True)
    cli.add_argument("--lecture", action="store_true", help="compare #59 with parallel lookups off and on")
    cli.add_argument("--short", action="store_true", help="independent short shuttle or loom session")
    cli.add_argument("--runs", type=int, default=30)
    options = cli.parse_args()
    if (options.short or options.case in ("shuttle", "loom")) and not options.lecture:
        cli.error("The lecture histories require --lecture")
    if options.short and options.case not in ("shuttle", "loom"):
        cli.error("--short requires shuttle or loom")
    if not 1 <= options.runs <= 100:
        cli.error("Choose 1..100 revision pairs per edit class")
    run(options)
