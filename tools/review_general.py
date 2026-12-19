#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded Linux comparison of the frozen corpus, including unsupported and failed histories."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, TimeoutError as WaitTimeout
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
    from .review_writes import writes
    from . import review_corpus as corpus, review_profile as profile
else:
    from review_writes import writes
    import review_corpus as corpus
    import review_profile as profile

base = profile.review
bp, bench, require = base.bp, base.bench, base.require
elapsed, sha, digest = bp.ed.elapsed, base.sha, base.digest
NATIVE = ("off", "on", "loader")
HITS = {"chapter", "line", "preamble"}
MISSING = re.compile(r"File .{1,160} not found|I can't find file|font .{1,120} cannot be found|"
                     r"module .{1,90} not found|not loadable: metric data", re.I)


def wait(pool, action, proc, folder, binary, points):
    task = pool.submit(action)
    deadline = time.monotonic() + 240
    while not task.done():
        if time.monotonic() > deadline:
            proc.kill()
            raise TimeoutError("Build took over 240 s")
        points.append(base.observe(proc, folder, binary))
        try:
            return task.result(timeout=.05)
        except WaitTimeout:
            if task.done():
                break
    return task.result()


def launch(cmd, directory, env, binary, pool, points):
    with subprocess.Popen(cmd, cwd=directory, env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
        try:
            raw, _ = wait(pool, proc.communicate, proc, directory, binary, points)
        finally:
            if proc.poll() is None:
                proc.kill()
    if proc.returncode:
        raise RuntimeError(raw[-1800:].decode(errors="replace"))
    return raw


def auxiliary(folder):
    return {p.name: sha(p) for p in folder.iterdir() if p.suffix in bench.AUX + (".nav", ".snm")}


def original(cmd, folder, entry, mode, row, invoke, *, control):
    previous = auxiliary(folder)
    row.update(processes=[], passes_ms=[], passes=0)
    stem = Path(entry).stem
    for number in range(1, bench.MAX_PASSES + 1):
        start = time.monotonic()
        row["passes"] = number
        (folder / (stem + ".pdf")).unlink(missing_ok=True)
        (folder / (stem + ".log")).unlink(missing_ok=True)
        raw = invoke([cmd, *base.TEX[1:-1], entry])
        log = (folder / (stem + ".log")).read_text(errors="replace")
        current = auxiliary(folder)
        changed = current != previous
        if control and number == 1 and not previous:
            # Preserve the earlier harness convention for the small, separate controls only.
            changed = any(not name.endswith(".aux") for name in current)
        previous = current
        proc = dict(tool="lualatex")
        if timing := bench.measurements.parse_profile(raw):
            proc["profile"] = timing
        if mode == "loader":
            for k, marker in (("loader_ms", "fontloader loaded"), ("init_ms", "initialization completed")):
                values = re.findall(r"luaotfload \| \w+ : " + marker + r" in ([0-9.]+) seconds", log)
                proc[k] = round(float(values[0])*1000) if len(values) == 1 else None
            proc["index_ms"] = list(map(int, re.findall(rb"Loading took (\d+) ms\.", raw)))
        row["processes"].append(proc)
        row["passes_ms"].append(elapsed(start))
        if not changed and not bench.REPEAT.search(log):
            return
    raise RuntimeError("Unstable references or auxiliary files")


class Installed(bp.ed.Client):
    """Use the installed executable's actual response, including rejected inputs."""
    def __init__(self, setup, work, entry, strict):
        super().__init__(setup.archive, work / "input", work / ("strict" if strict else "preview"),
                         not strict, not strict, strict=strict, env=setup.env.copy(),
                         engine=None if strict else setup.engine)
        self.cmd[self.cmd.index("--receipts")-1] = Path(__file__).resolve().with_name("review_writes.py")
        self.cmd[self.cmd.index("--output")-1] = work / "input" / entry
        if not strict:
            self.cmd.extend(["--parallel-lookups", "--layout-aux"])
        self.setup = setup

    def build(self, row, seq, points, expected):
        if not self.process:
            self.process = subprocess.Popen(self.cmd, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.PIPE if self.strict else subprocess.DEVNULL)
        p = self.process
        if self.strict:
            try:
                raw, error = wait(self.setup.pool, p.communicate, p, self.output, self.setup.binary, points)
                if p.returncode:
                    raise RuntimeError(error[-1600:].decode(errors="replace"))
            finally:
                if p.poll() is None:
                    p.kill()
                p.wait()
                self.process = None
        else:
            p.stdin.write(f"{seq}\n".encode())
            p.stdin.flush()
            raw = wait(self.setup.pool, p.stdout.readline, p, self.output, self.setup.binary, points)
        response = json.loads(raw)
        require(response.get("seq", seq) == seq and response.get("verified") is self.strict
                and response["status"] == ("verified" if self.strict else "unverified"),
                response.get("error", "Invalid CLI delivery"))
        require(response["revision"] == expected, "Wrong revision returned by CLI")
        if self.strict:
            require({c["stage"] for c in response["calls"]} == {"clean", "full"}, "Missing independent run")
        row.update(response)
        row["deliveries"] = row.pop("profile")
        row["passes"] = len(response["calls"])
        path = self.output / response["output"]
        require(sha(path) == response["sha256"], "Published file changed")
        return path


def recorded(folder, stem, files, fmt, row):
    log = (folder / (stem + ".log")).read_text(errors="replace")
    require(not bench.REPEAT.search(log), "References unresolved")
    if issue := bench.BAD.search(log):
        raise RuntimeError(log[issue.start():].splitlines()[0])
    require(all((folder / n).read_bytes() == data for n, data in files.items()), "Modified source")
    generated = {p.relative_to(folder).as_posix(): sha(p) for p in folder.rglob("*")
                 if p.is_file() and p.relative_to(folder).as_posix() not in files
                 and p.name not in {stem + ext for ext in (".log", ".fls", ".pdf")}}
    row.update(generated=generated, aux={k: h for k, h in generated.items() if Path(k).suffix in bench.AUX},
               warnings=[s for s in log.splitlines() if "Warning:" in s or "Underfull " in s])
    inputs = bench.measurements.tex_inputs(folder, jobname=stem, all_recorded=True)["files"]
    others = [f for f in inputs if f["scope"] != "project"]
    require([f["sha256"] for f in others if f["kind"] == "format"] == [fmt], "Wrong format")
    row.update(resources=digest(others), recorded=[f["name"] for f in inputs if f["scope"] == "project"])
    return others


def inventory(path):
    with bench.pdf_semantics.pymupdf.open(path) as pdf:
        return sorted({(g["font"], g["code"], g["gid"]) for p in pdf for g in bench.pdf_semantics.glyph_trace(p)})


def output_counts(row, pdf_name):
    """Keep actual counts. Source copies and diagnostic streams are separate."""
    watches = [d["write_closes"] for d in row["deliveries"]] if "deliveries" in row else [row["write_closes"]]
    return {name: sum(watch.get(name, 0) for watch in watches) for name in [pdf_name, *row["generated"]]}


def changed_writes(reference, candidate):
    # Compare per-pass multiplicities separately from the number of passes and cumulative side effects.
    counts, passes = reference
    actual = candidate["outputs"]
    return sorted(k for k in counts.keys() | actual.keys()
                  if actual.get(k, 0)*passes != counts.get(k, 0)*candidate["passes"])


def inspect(path, row, ref, mode, *, exact=False):
    # Optional reduction in *offline* scoring cost. Only the current in-memory
    # reference may supply the PDF fields, after literal whole-file equality.
    # Even a trailer-only difference goes through every PDF reader as before.
    if exact and ref is not None and path.read_bytes() == ref[1]:
        require(sha(path) == ref[0]["pdf_sha256"], "Unbound PDF reference")
        pdf = ref[0]
    else:
        pdf = bp.daily.check_pdf(path)
    proof = dict(pdf, **{k: row[k] for k in ("aux", "generated", "warnings")})
    row.update(pdf_sha256=proof["pdf_sha256"], pages=len(proof["pages"]), proof=digest(proof),
               visual=digest([p["pixels"] for p in proof["pages"]]))
    if mode in ("on", "off"):
        # The existing table exception allows an absent outer-paragraph marker, e.g. a picture.
        no_paragraph = any(not p.get("profile", {}).get("first_paragraph_ns") for p in row["processes"])
        profile.profile_engine.check_sample(dict(row, pages=proof["pages"]), mode == "on",
                                            case="table" if no_paragraph else None)
        if mode == "on":
            row.update(profile.breakdown(row))
    if ref is None:
        row["symbols"] = inventory(path)
        return proof, path.read_bytes(), row["resources"], (row["outputs"], row["passes"])
    clean, data, resources, counts = ref
    row["bytes"] = base.layout.byte_difference(data, path.read_bytes())
    differences = bench.differences(clean, proof)
    differences += [k for k in ("glyphs", "generated", "warnings") if clean[k] != proof[k]]
    if "resources" in row and row["resources"] != resources:
        differences.append("recorded external inputs")
    if row["bytes"] == "other":
        differences.append("unexplained bytes")
    row["write_changes"] = changed_writes(counts, row)
    if row["write_changes"]:
        differences.append("output write counts")
    row["differences"] = differences


def decision(mode, row, first):
    if row.get("differences"):
        return "wrong"
    if mode == "snap":
        if row["decision"] in HITS:
            return "hit" if not first else "unexpected"
        if row["decision"] == "full":
            return "cold" if first else "fallback"
        return "unexpected"
    if mode == "preview":
        session = row.get("engine_session", {})
        if session.get("decision") == "hit":
            return "hit" if not first else "unexpected"
        if session.get("decision") == "fallback":
            return "fallback"
        return "cold" if first else "miss"
    return "ok"


def check_warmup(initial, current):
    """Cache population is isolated. Both unmodified originals must produce the same delivery."""
    before, after = initial[0].copy(), current[0].copy()
    before.pop("pdf_sha256")
    after.pop("pdf_sha256")
    require(before == after and initial[3] == current[3]
            and base.layout.byte_difference(initial[1], current[1]) != "other",
            "Clean original changed after font-cache preparation")


class Setup:
    def __init__(self, args, work, pool, report):
        self.pool = pool
        twins, self.engine = args.twins.resolve(), args.engine.resolve()
        _, build, record = bp.session.engines(twins, self.engine)
        settings, configs = bp.native.runtime(twins, create=False)
        plans, self.fmt = profile.profile_engine.engines(twins, args.profile.resolve())
        require(settings == record["inline"]["settings"] and configs == build["texmf_cnf_sha256"]
                and record["recipe"][0] == build["recipe"][0] and build["optimization"] == "O2"
                and self.fmt == build["format_sha256"], "Different source, runtime or optimization")
        self.binary = twins / "bin/luahbtex"
        (work / "bin").mkdir()
        launcher = work / "bin/lualatex"
        launcher.symlink_to(self.binary)
        self.engines = {k: plans[k] if k in NATIVE and k != "loader" else str(launcher)
                        for k in ("retained", "clean", *NATIVE)}
        self.env = base.local_env(work, settings)
        self.program, proof = base.check_tool(args.tenkana.resolve(), work, self.env)
        prefix = work / "install"
        bp.daily.package_preview.manage("install", prefix)
        self.archive = prefix / bp.daily.package_preview.PROGRAM
        require(sha(self.archive) == base.PREVIEW, "Use the #61 archive")
        self.gate = corpus.selector(work) if args.group == "variants" else None
        report.update(tenkana=base.PACKAGE, preview=base.PREVIEW, probe=proof, binary=sha(self.binary),
                      session=record["binary"]["sha256"], fmt=self.fmt, upstream=build["upstream"]["commit"],
                      profile=sha(args.profile / "bin/novatex"), readers=bench.pdf_semantics.VERSIONS,
                      host=bench.measurements.host(), driver=sha(Path(__file__)), corpus=sha(Path(corpus.__file__)),
                      observer=sha(Path(__file__).with_name("review_writes.py")))


def stage(folder, files, restore):
    folder.mkdir(exist_ok=True)
    for name, data in files.items():
        path = folder / name
        if path.parent != folder:
            require(not Path(name).is_absolute() and ".." not in Path(name).parts
                    and path.resolve().is_relative_to(folder.resolve()), "Escaping input")
            path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            if path.read_bytes() == data:
                continue
            if restore:
                old = path.stat()
                require(old.st_size == len(data), "Expected an equal-length edit")
                path.write_bytes(data)
                os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
                require(path.stat().st_mtime_ns == old.st_mtime_ns, "Timestamp restoration failed")
                continue
        path.write_bytes(data)


def classify_error(exc, mode):
    if MISSING.search(str(exc)):
        return "missing"
    if mode == "clean":
        return "reference-failure"
    if mode in ("preview", "strict") and "unsupported" in str(exc).lower():
        return "unsupported"
    return "failed"


def markers(row, folder, mode, offset):
    if mode in ("preview", "strict"):
        # Compare both independent deliveries, including discarded side effects.
        stages = [s["stage"] for s in row["deliveries"]]
        valid = stages == (["clean", "full"] if mode == "strict" else ["preview"])
        for stage in row["deliveries"]:
            count = sum(c["stage"] == stage["stage"] for c in row["calls"])
            if stage.get("ledger") != "PB" * count or stage["write_closes"].get("audit.events") != 2*count:
                valid = False
        stage_name = "full" if mode == "strict" else "preview"
        expected = b"PB" * sum(c["stage"] == stage_name for c in row["calls"])
        row["events_sha256"] = row["generated"].get("audit.events")
        row["writes_ok"] = valid and row["events_sha256"] == bench.sha(expected)
    else:
        witness = folder / "audit.events"
        stream = witness.read_bytes() if witness.is_file() else b""
        row.update(ledger=stream[offset:].decode("ascii"), events_sha256=bench.sha(stream))
        row["writes_ok"] = (row["passes"] > 0 and row["ledger"] == "PB" * row["passes"]
                            and row["write_closes"].get("audit.events") == len(row["ledger"]))
    # This append history has its own per-pass invariant, unlike an overwritten auxiliary.
    row["generated"].pop("audit.events", None)


def attempt(setup, clients, mode, folder, project, files, step, i, row, ref):
    entry = project["entry"]
    stem = Path(entry).stem
    cli = mode in clients
    binary = setup.binary
    points = []
    start = time.monotonic()

    def invoke(cmd):
        return launch(cmd, folder, setup.env, binary, setup.pool, points)

    try:
        if cli:
            path = clients[mode].build(row, i+1, points, step["sha256"])
        else:
            ledger = folder / "audit.events"
            offset = ledger.stat().st_size if ledger.exists() else 0
            path = folder / (stem + ".pdf")
            with writes(folder, row):
                if mode in ("plain", "snap"):
                    flags = ["--no-snapshots"] if mode == "plain" else []
                    raw = invoke([*setup.program, "-v", *flags, *base.TEX[:-1], entry])
                    output = raw.decode(errors="replace")
                    row["trace"] = [s[9:] for s in output.splitlines() if s.startswith("tenkana: ")]
                    row.update(base.trace(output))
                    require(not flags or set(row["events"]) <= {"plain"}, "Snapshot in disabled arm")
                else:
                    original(setup.engines[mode], folder, entry, mode, row, invoke,
                             control=project["group"] == "control")
    finally:
        row.update(ms=elapsed(start), scans=len(points), missing=points.count(None),
                   peaks_kib={k: max((p[k] for p in points if p), default=None) for k in base.memory.FIELDS})
    if mode == "snap":
        row["idle_kib"] = base.observe(None, folder, binary)
    if mode == "preview":
        row["idle_kib"] = base.observe(clients[mode].process, folder, binary)
    started = time.monotonic()
    try:
        if not cli:
            others = recorded(folder, stem, files, setup.fmt, row)
            if mode == "clean":
                row["dependencies"] = others
            elif ref[2] != row["resources"]:
                row["dependencies"] = others
        if project["id"] == "writes":
            markers(row, folder, mode, 0 if cli else offset)
        row["outputs"] = output_counts(row, stem + ".pdf")
        result = inspect(path, row, ref, mode)
        if not row.get("writes_ok", True):
            row.setdefault("differences", []).append("output write history")
        if i and not row["passes"]:
            row.setdefault("differences", []).append("skipped a changed revision")
        row["outcome"] = decision(mode, row, not i)
        return result
    finally:
        row["audit_ms"] = elapsed(started)


def run_history(setup, work, project, versions, report):
    key = project["id"]
    clients = {k: Installed(setup, work, project["entry"], k == "strict")
               for k in project["steps"][0]["order"] if k in ("preview", "strict")}
    stopped = {}
    rows = report["rows"] = []
    try:
        for i, (step, files) in enumerate(versions):
            order = ["clean", *step["order"]]
            if project["group"] != "control" and i < 2:
                order.extend(NATIVE if i == 0 else reversed(NATIVE))
            builds = {}
            item = dict(revision=step["sha256"], edit=step["edit"], order=order, builds=builds)
            rows.append(item)
            stage(work / "input", files, key == "timestamp")
            if setup.gate:
                item["selector"] = corpus.admission(setup.gate, work / "input", project["entry"], files)
            ref = None
            for mode in order:
                row = builds[mode] = {}
                reason = stopped.get(mode) or stopped.get("clean")
                if reason:
                    row.update(outcome="blocked", reason=reason)
                    continue
                folder = work / (f"clean-{i}" if mode == "clean" else mode)
                inputs = files.copy()
                if mode == "loader":
                    inputs["luaotfload.conf"] = b"[run]\nlog-level = 3\n"
                if mode not in clients:
                    stage(folder, inputs, key == "timestamp")
                try:
                    prepare = mode == "clean" and not i and project["group"] != "control"
                    if prepare:
                        # Same rule for every root, before launching any of the measured tools.
                        stage(work / "prepare", inputs, False)
                        initial = attempt(setup, clients, mode, work / "prepare", project, inputs,
                                          step, i, row, None)
                        require(row["outcome"] == "ok", "Problem during independent preparation")
                        report["font_warmup"] = row
                        row = builds[mode] = {}
                    evidence = attempt(setup, clients, mode, folder, project, inputs, step, i, row, ref)
                    if mode == "clean":
                        ref = evidence
                        if prepare:
                            check_warmup(initial, ref)
                            row["warmup_inputs_changed"] = initial[2] != ref[2]
                        if i and row["visual"] == rows[i-1]["builds"]["clean"]["visual"]:
                            row["outcome"] = "invisible-edit"
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                    row.update(outcome=classify_error(exc, mode), error=str(exc)[-1500:])
                if row["outcome"] not in ("ok", "cold", "fallback", "hit", "miss"):
                    stopped[mode] = f"{step['edit']} {mode} {row['outcome']}"
                print(key, step["edit"], mode, row["outcome"], round(row.get("ms", 0)),
                      row.get("passes"), row.get("differences", []),
                      row.get("engine_session", row.get("decision", "")), row.get("error", "")[-175:], flush=True)
    finally:
        close = report["close_ms"] = {}
        errors = []
        for mode, client in clients.items():
            try:
                close[mode] = client.close()
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                errors.append(str(exc))
        for mode in ("plain", "snap"):
            folder = work / mode
            if not folder.exists():
                continue
            start = time.monotonic()
            try:
                subprocess.run([*setup.program, "--clean", "lualatex", project["entry"]], env=setup.env,
                               cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, timeout=20, check=True)
                require(not base.snapshot_processes(folder, setup.binary), "Live holder after shutdown")
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                errors.append(str(exc))
            close[mode] = elapsed(start)
        require(not errors, ", ".join(errors))


def totals(report):
    entries = report["rows"]
    result = {}
    for mode in entries[0]["order"]:
        builds = [r["builds"][mode] for r in entries if mode in r["builds"]]
        types = Counter(b["outcome"] for b in builds)
        full = not types.keys() - {"ok", "hit", "miss", "fallback", "cold"}
        cost = round(sum(b.get("ms", 0) for b in builds) + report["close_ms"].get(mode, 0), 3)
        result[mode] = dict(outcomes=dict(types), complete=full, spent_ms=cost, total_ms=cost if full else None,
                            passes=sum(b.get("passes", 0) for b in builds),
                            audit_ms=round(sum(b.get("audit_ms", 0) for b in builds), 3),
                            peak_pss_kib=max((b["peaks_kib"]["pss"] for b in builds
                                              if b.get("peaks_kib", {}).get("pss")), default=None))
    report["totals"] = result


def population(projects, results):
    """Count every registered history. There is no estimate for a truncated total."""
    require(set(results) == {p["id"] for p in projects}, "Missing registered project")
    result = {}
    for mode in ("clean", *corpus.MODES):
        completed = first = edits = hits = spent = 0
        outcomes = Counter()
        for project in projects:
            item = results[project["id"]]
            edits += len(project["steps"])-1
            if "unavailable" in item:
                outcomes["unavailable"] += len(project["steps"])
                continue
            require(len(item["rows"]) == len(project["steps"]), "Truncated history")
            summary = item["totals"][mode]
            completed += summary["complete"]
            spent += summary["spent_ms"]
            outcomes.update(summary["outcomes"])
            initial = item["rows"][0]["builds"][mode]["outcome"]
            first += initial in ("ok", "cold", "fallback")
            hits += sum(r["builds"][mode]["outcome"] == "hit" for r in item["rows"][1:])
        result[mode] = dict(registered=len(projects), initial_ok=first, complete=completed,
                            edits=edits, hits=hits, outcomes=dict(outcomes), spent_ms=round(spent, 3),
                            mean_total_ms=round(spent/len(projects), 3) if completed == len(projects) else None)
    return result


def run(args):
    require(sys.platform == "linux" and platform.machine() == "x86_64" and os.getuid() != 0,
            "Unprivileged Linux x86-64 only")
    plan = corpus.register()
    report = dict(plan=plan, group=args.group, results={}, finished=False)
    root = bp.native.destination(args.output)
    output = root / "report.json"
    output.write_text(json.dumps(report))
    saved = bench.ENV.copy()
    controls = {}
    if args.group in ("variants", "risks"):
        cases = list(corpus.variants() if args.group == "variants" else corpus.risks())
        projects = [p for p, _ in cases]
        controls = {p["id"]: list(zip(p["steps"], v)) for p, v in cases}
    else:
        projects = [p for p in plan["projects"] if p["group"] == args.group]
    try:
        with tempfile.TemporaryDirectory(dir=root) as d, ThreadPoolExecutor(max_workers=1) as pool:
            setup = Setup(args, Path(d), pool, report)
            bench.ENV.clear()
            bench.ENV.update(setup.env)
            for p in projects:
                key = p["id"]
                item = report["results"][key] = dict(entry=p["entry"], steps=p["steps"])
                try:
                    versions = controls.get(key) or corpus.histories(p, args.docs, args.dist)
                except (ValueError, OSError) as exc:
                    item.update(unavailable=str(exc))
                    print(key, "unavailable", str(exc), flush=True)
                    continue
                with tempfile.TemporaryDirectory(dir=d) as directory:
                    workspace = Path(directory)
                    if key == "shadow":
                        lower = workspace / "lower"
                        lower.mkdir()
                        (lower / "gauge.tex").write_bytes(br"\def\marking{Lower}")
                        setup.env["TEXINPUTS"] = f".:{lower}:"
                    try:
                        run_history(setup, workspace, p, versions, item)
                        totals(item)
                    finally:
                        setup.env.pop("TEXINPUTS", None)
                        output.write_text(json.dumps(report))
            require(sha(setup.archive) == base.PREVIEW and sha(args.tenkana) == base.PACKAGE
                    and sha(setup.binary) == report["binary"], "Tool changed")
            if not controls:
                report["population"] = population(projects, report["results"])
            report["finished"] = True
    finally:
        bench.ENV.clear()
        bench.ENV.update(saved)
        output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("twins", "engine", "profile", "tenkana", "output"):
        parser.add_argument("--"+name, required=True, type=Path)
    parser.add_argument("--docs", type=Path, default=Path("/usr/share/doc/texlive-doc"))
    parser.add_argument("--dist", type=Path, default=Path("/usr/share/texlive/texmf-dist"))
    parser.add_argument("--group", required=True, choices=("study", "holdout", "variants", "risks"))
    run(parser.parse_args())
