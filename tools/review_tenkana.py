#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Local review only. Compare complete outputs and keep unlike guarantees separate."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import time

if __package__:
    from . import bench_layout as layout, check_large, lecture_memory as memory
else:
    import bench_layout as layout
    import check_large
    import lecture_memory as memory

bp, bench, require = layout.bp, layout.bench, layout.require
identify = bp.daily.bench_edits.identify
digest = bench.measurements.digest
sha = bp.native.sha
PACKAGE = "7c929457bd0a58243991ccb85f657e29bc14551eaeb1fa9a0df86835fad625d7"
PREVIEW = "19b57b3cdda657b4ffffc4914a8d99a4d1da9b464718a71f40dff8f945af371f"
MODES = ("retained", "clean", "plain", "snap", "preview")
TEX = ["lualatex", "-interaction=nonstopmode", "-halt-on-error", "-file-line-error",
       "-no-shell-escape", "--nosocket", "-recorder", "main.tex"]


def history(case, repeats):
    if case in ("holdout", "canopy"):
        yield from layout.history(case)
    elif case == "echo":
        for label, files in bp.history(case, repeats):
            if label == "preamble":
                # This fixture has no visible first-line indent.
                files = bp.change(files, "main.tex", r"\setlength{\parindent}{3em}",
                                  r"\addtolength{\hoffset}{5pt}")
            yield label, files
        yield "restore", bp.revision(case, 0, 0)
    elif case == "book":
        first = check_large.sources("book", False)
        yield "first", first
        for i in range(1, repeats+1):
            yield "tail", bp.change(first, "islands.tex", "Harbour light", f"Harbour light {i:02}")
        yield "undo", first
        yield "grow", check_large.sources("book", True)
        yield "restore", first


def order(i):
    # Complete ten-row blocks balance positions and preceding modes.
    offsets = (0, 1, 4, 2, 3)
    if i % 10 >= 5:
        offsets = offsets[::-1]
    return [MODES[(i+j) % 5] for j in offsets]


def trace(output):
    """Decode 1.1.1 verbose events. A pass-two resume is not a resumed edit."""
    lines = [s[9:] for s in output.splitlines() if s.startswith("tenkana: ")]
    kinds = {"full run": "full", "plain run": "plain",
             "resumed from the preamble snapshot": "preamble"}
    passes, locations = [], []
    for line in lines:
        if line.startswith("pass "):
            found = re.fullmatch(r"pass (\d+) \((.+), [\d.]+s\)\.", line)
            require(found and int(found[1]) == len(passes)+1, "Unrecognized pass trace")
            kind = found[2]
            locations.append(kind)
            if kind.startswith("resumed before "):
                passes.append("chapter")
            elif re.fullmatch(r"resumed at line [1-9][0-9]* of .+", kind):
                passes.append("line")
            else:
                require(kind in kinds, f"Unknown pass type {kind}")
                passes.append(kinds[kind])
    hit = "nothing changed; the output is up to date." in lines
    require(len(passes) <= 4 and bool(passes) != hit and not any("references still changing" in x for x in lines),
            "No convergence or ambiguous pass count")
    reason = next((s for s in lines if "full run, no time saved" in s or "snapshots unavailable" in s), "")
    if reason:
        reason = ("preamble" if "preamble" in reason else "unavailable" if "unavailable" in reason
                  else "rejected")
    return dict(events=passes, decision="result" if hit else passes[0],
                reason=reason, passes=len(passes), descriptions=locations, trace_sha256=digest(lines))


def local_env(work, settings):
    # No inherited tokens, external tools, user config or saved memory images.
    for name in ("home", "cache", "temp"):
        (work / name).mkdir(mode=0o700)
    env = {k: bench.ENV[k] for k in ("SOURCE_DATE_EPOCH", "FORCE_SOURCE_DATE", "TZ", "TEXMFHOME")
           if k in bench.ENV}
    env.update(settings)
    env.update(PATH=f"{work}/bin:/usr/bin:/bin", HOME=str(work / "home"),
               XDG_CACHE_HOME=str(work / "cache"), TMPDIR=str(work / "temp"),
               LANG="C.UTF-8", LC_ALL="C.UTF-8", TENKANA_SAVE_LIMIT="0", TENKANA_TTL="3600")
    return env


def check_tool(tool, work, env):
    require(sha(tool) == PACKAGE, "Expected the pinned TeX Live executable, see the review notes")
    program = [str(tool)]
    evidence = {}
    for option in ("--version", "--help"):
        data = subprocess.check_output([*program, option], env=env, cwd=work, timeout=10)
        if option == "--version":
            require(data.startswith(b"tenkana 1.1.1\n"), "Different Tenkana version")
        else:
            require(all(k in data for k in (b"--no-snapshots", b"--clean", b"--verbose",
                                            b"reruns TeX until the references settle")), "Different CLI")
        evidence[option] = bench.sha(data)
    return program, evidence


def output_files(folder, files):
    log = (folder / "main.log").read_text(errors="replace")
    require(not bench.BAD.search(log) and not bench.REPEAT.search(log), "Problem in final log")
    require(all((folder / k).read_bytes() == data for k, data in files.items()), "Modified input")
    generated = {f.relative_to(folder).as_posix(): sha(f) for f in folder.rglob("*")
                 if f.is_file() and f.relative_to(folder).as_posix() not in files
                 and f.name not in ("main.log", "main.pdf", "main.fls")}
    return dict(aux={k: h for k, h in generated.items() if Path(k).suffix in bench.AUX},
                generated=generated, warnings=[s for s in log.splitlines() if "Warning:" in s or "Underfull " in s])


def resources(folder, fmt):
    manifest = bench.measurements.tex_inputs(folder, all_recorded=True)
    foreign = [f for f in manifest["files"] if f["scope"] != "project"]
    require([f["sha256"] for f in foreign if f["kind"] == "format"] == [fmt], "Different format")
    return dict(count=len(foreign), digest=digest(foreign),
                fonts=sorted(f["name"] for f in foreign if f["kind"] == "font"))


def evidence(builds, paths, files, case, label, fmt):
    start = time.monotonic()
    for k in ("clean", "retained", "plain", "snap"):
        if k in paths:
            folder = paths[k].parent
            builds[k].update(output_files(folder, files), resources=resources(folder, fmt))
    differences = bp.compare(builds, paths, reference="clean")
    ref = paths["clean"].read_bytes()
    for mode, path in paths.items():
        contents = path.read_bytes()
        require(bench.sha(contents) == builds[mode]["pdf_sha256"], "Changed PDF during audit")
        builds[mode]["bytes"] = layout.byte_difference(ref, contents)
        if mode in ("retained", "plain", "snap") and builds[mode]["resources"] != builds["clean"]["resources"]:
            differences[mode].append("external resource set")
    if case == "book":
        proof = bench.fingerprint(paths["clean"], 120, include_words=True)
        check_large.check_contents(paths["clean"].parent, case, label == "grow", proof["pages"])
    if case in ("holdout", "canopy"):
        expected = b"open\nclose\n" if case == "canopy" else b"basin:2\nledger:3\nbounds:4\n"
        require(builds["clean"]["generated"]["main.events"] == bench.sha(expected), "Unexpected writes")
    return differences, bp.ed.elapsed(start)


def snapshot_processes(folder, binary):
    """Include reparented holders of this private project, with PID-reuse checks."""
    result = []
    for path in Path("/proc").glob("[0-9]*"):
        try:
            if ((path / "comm").read_text().startswith("tenkana-snap-")
                    and (path / "cwd").samefile(folder) and (path / "exe").samefile(binary)):
                result.append((int(path.name), memory.identity(path)[1]))
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
    return result


def observe(proc, folder, binary):
    """Same-sweep rollups, never add a detached holder twice."""
    links = memory.live_rss.parents()
    queue = snapshot_processes(folder, binary)
    if proc is not None:
        queue.append((proc.pid, None))
    totals = dict.fromkeys(memory.FIELDS, 0)
    seen = set()
    try:
        while queue:
            pid, stamp = queue.pop()
            if pid in seen:
                continue
            path = Path("/proc") / str(pid)
            before = memory.identity(path)
            if stamp is not None and before[1] != stamp:
                return None
            group = memory.rollup((path / "smaps_rollup").read_text().splitlines())
            if before != memory.identity(path):
                return None
            for k in totals:
                totals[k] += group[k]
            seen.add(pid)
            queue.extend((p, None) for p in links.get(pid, ()))
    except (OSError, ValueError, KeyError, IndexError):
        return None
    return totals if seen else None


def tenkana(program, flags, folder, env, binary, pool, sample):
    samples = []
    start = time.monotonic()
    with subprocess.Popen([*program, "-v", *flags, *TEX], cwd=folder, env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
        future = pool.submit(proc.communicate, timeout=180)
        try:
            while sample and not future.done():
                samples.append(observe(proc, folder, binary))
                time.sleep(.05)
            raw, _ = future.result()
            elapsed = bp.ed.elapsed(start)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    require(proc.returncode == 0, f"Tenkana exited {proc.returncode}")
    row = trace(raw.decode(errors="replace"))
    if flags:
        require(set(row["events"]) <= {"plain"}, "Unexpected snapshot in control")
    row["ms"] = elapsed
    if sample:
        row.update(idle_kib=observe(None, folder, binary), scans=len(samples), missing=samples.count(None),
                   peaks_kib={k: max((s[k] for s in samples if s), default=None) for k in memory.FIELDS})
    return row, folder / "main.pdf"


def summary(report):
    rows = report["rows"]
    totals = report["totals"] = {}
    for mode in MODES:
        builds = [r["builds"][mode] for r in rows]
        totals[mode] = dict(ms=round(sum(b["ms"] for b in builds)+report["close_ms"].get(mode, 0), 3),
                            passes=sum(b["passes"] for b in builds),
                            decisions=dict(Counter(b.get("decision", "ordinary") for b in builds)))
    if not report["pairs"]:
        return
    groups = report["groups"] = {}
    for label in ("main", "external", "tail"):
        data = [r["builds"] for r in rows if r["label"] == label]
        if not data:
            continue
        group = groups[label] = {m: bench.summary([b[m] for b in data]) for m in MODES}
        for base in ("retained", "plain"):
            pairs = [(b[base], b["snap"]) for b in data]
            group[base+"_vs_snap"] = dict(delta=bench.measurements.paired_summary(pairs),
                                           ratio=bp.daily.bench_experiment.ratio(pairs),
                                           slower=sum(a["ms"] < b["ms"] for a, b in pairs))


def eligible(screen, report):
    keys = ("case", "tool", "host", "reference", "fmt", "preview", "candidate", "optimization",
            "probe", "readers", "upstream")
    if (screen.get("checked") is not True or screen.get("pairs") is not False
            or any(screen.get(k) != report[k] for k in keys)):
        return False
    expected = [(label, identify(files)["revision"]) for label, files in history(report["case"], 1)]
    rows = screen.get("rows", [])
    if (screen.get("plan") != digest(expected)
            or [(r["label"], r["revision"]) for r in rows] != expected):
        return False
    for i, row in enumerate(rows):
        modes = set(MODES)
        if i == len(rows)-1:
            modes.add("strict")
        if (set(row["builds"]) != modes or set(row["differences"]) != modes - {"clean"}
                or any(row["differences"].values())):
            return False
        if row["label"] in ("main", "external", "tail"):
            first = row["builds"]["snap"]["events"][:1]
            if not first or first[0] not in ("preamble", "chapter", "line"):
                return False
    return report["case"] in ("echo", "book")


def replay(args, report, work):
    twins, engine = args.twins.resolve(), args.engine.resolve()
    path = args.tenkana.resolve()
    engines, build, record = bp.session.engines(twins, engine)
    settings, configs = bp.native.runtime(twins, create=False)
    require(settings == record["inline"]["settings"] and configs == build["texmf_cnf_sha256"]
            and record["recipe"][0] == build["recipe"][0] and build["optimization"] == "O2",
            "Different runtime or optimization")
    binary = twins / "bin/luahbtex"
    (work / "bin").mkdir()
    launcher = work / "bin/lualatex"
    launcher.symlink_to(binary)
    env = local_env(work, settings)
    program, proof = check_tool(path, work, env)
    prefix = work / "install"
    bp.daily.package_preview.manage("install", prefix)
    archive = prefix / bp.daily.package_preview.PROGRAM
    require(sha(archive) == PREVIEW, "Recreate the exact #61 package")
    report.update(tool=PACKAGE, probe=proof, preview=PREVIEW, reference=sha(binary),
                  candidate=record["binary"]["sha256"], host=bench.measurements.host(),
                  upstream=build["upstream"]["commit"], optimization=build["optimization"],
                  fmt=build["format_sha256"], readers=bench.pdf_semantics.VERSIONS)
    sample = not args.pairs
    if args.pairs:
        screen = json.loads(args.pairs.read_text())
        require(eligible(screen, report), "No matching successful snapshot screen")
        report["screen_sha256"] = sha(args.pairs)
    source = work / "input"
    preview = bp.ed.Client(archive, source, work / "preview", True, True, env=env.copy(), engine=engine)
    preview.cmd += ["--parallel-lookups", "--layout-aux"]
    strict = bp.ed.Client(archive, source, work / "strict", False, False, strict=True, env=env.copy())
    steps = list(history(args.case, 1 if sample else 30))
    report["plan"] = digest([(label, identify(files)["revision"]) for label, files in steps])
    counts, offsets = Counter(), {}
    bench.ENV.clear()
    bench.ENV.update(env)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            for i, (label, files) in enumerate(steps):
                sequence = order(counts[label]+offsets.setdefault(label, i))
                counts[label] += 1
                if sample and i == len(steps)-1:
                    sequence.append("strict")
                builds, paths = {}, {}
                item = dict(label=label, order=sequence, builds=builds, **identify(files))
                report["rows"].append(item)
                revision = digest(sorted(item["source_sha256"].items()))
                for name in ("retained", "plain", "snap", "input"):
                    bp.st.stage(work / name, files)
                with tempfile.TemporaryDirectory(dir=work) as d:
                    bp.st.stage(Path(d), files)
                    for mode in sequence:
                        folder = Path(d) if mode == "clean" else work / mode
                        if mode in ("plain", "snap"):
                            flags = ["--no-snapshots"] if mode == "plain" else []
                            row, pdf = tenkana(program, flags, folder, env, binary, pool, sample)
                        elif mode in ("preview", "strict"):
                            client = preview if mode == "preview" else strict
                            mon = memory.Memory(binary if mode == "strict" else engine / "bin/novatex")
                            row, pdf = client.request(pool, i+1, label, monitor=mon if sample else False)
                            require(row["revision"] == revision, "Wrong CLI revision")
                            if sample:
                                info = mon.report()
                                row.update(peaks_kib=info["peaks_kib"], scans=len(mon.samples), missing=info["missing"])
                                if client.process:
                                    mon.sample(client.process)
                                    row["idle_kib"] = mon.samples[-1].get("sum")
                            row["passes"] = len(row["calls"])
                            if mode == "strict":
                                require({c["stage"] for c in row["calls"]} == {"clean", "full"},
                                        "Missing independent delivery")
                        elif sample:
                            mon = memory.Memory(binary)
                            row, pdf = memory.retained(pool, bp.ed, str(launcher), folder, files, mon)
                            info = mon.report()
                            row.update(peaks_kib=info["peaks_kib"], scans=len(mon.samples), missing=info["missing"])
                        else:
                            row, pdf = bp.ed.original(str(launcher), folder, files)
                        builds[mode], paths[mode] = row, pdf
                    diff, cost = evidence(builds, paths, files, args.case, label, report["fmt"])
                    item.update(differences=diff, audit_ms=cost)
                    if args.pairs and not i:
                        require(screen["rows"][0]["builds"]["clean"]["resources"] == builds["clean"]["resources"],
                                "Resources changed since screen")
                    previous = report["rows"][-2] if i else None
                    if previous and label != "unchanged":
                        require(previous["revision"] != item["revision"]
                                and all(b["passes"] > 0 for b in builds.values()), "Stale result on real edit")
                        if label in ("main", "tail", "external", "grow", "restore") or (
                                args.case == "echo" and label == "preamble"):
                            require(previous["builds"]["clean"]["visual_sha256"] != builds["clean"]["visual_sha256"],
                                    "Unobservable change")
                    print(i, label, [round(builds[m]["ms"]) for m in MODES],
                          [builds[m]["passes"] for m in MODES], builds["snap"]["events"],
                          builds["snap"]["reason"], {k: v for k, v in diff.items() if v}, flush=True)
                    require(not any(diff.values()), "Output or resource mismatch")
    finally:
        report["close_ms"]["preview"] = preview.close()
        strict.close()
        for mode in ("plain", "snap"):
            if (work / mode).exists():
                start = time.monotonic()
                subprocess.run([*program, "--clean", "lualatex", "main.tex"], cwd=work / mode, env=env,
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=20, check=True)
                report["close_ms"][mode] = bp.ed.elapsed(start)
                require(not snapshot_processes(work / mode, binary), "Live holder after clean")
    require(sha(path) == PACKAGE and sha(archive) == PREVIEW and
            bp.session.engines(twins, engine) == (engines, build, record), "Tool changed during replay")
    summary(report)
    report["checked"] = True
    print(report["totals"])


def run(args):
    require(sys.platform == "linux" and platform.machine() == "x86_64" and os.getuid() != 0,
            "Use an unprivileged Linux x86-64 user")
    root = bp.native.destination(args.output)
    report = dict(checked=False, case=args.case, pairs=bool(args.pairs), rows=[], close_ms={})
    saved = bench.ENV.copy()
    try:
        with tempfile.TemporaryDirectory(dir=root) as folder:
            replay(args, report, Path(folder))
    finally:
        bench.ENV.clear()
        bench.ENV.update(saved)
        bench.save_report(report, root / "review.json")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("twins", "engine", "tenkana", "output"):
        cli.add_argument("--"+name, type=Path, required=True)
    cli.add_argument("--case", choices=("echo", "book", "holdout", "canopy"), required=True)
    cli.add_argument("--pairs", type=Path, help="successful review.json for this case, run 30 edits per class")
    args = cli.parse_args()
    if args.pairs and args.case not in ("echo", "book"):
        cli.error("Keep the original short writing histories")
    run(args)
