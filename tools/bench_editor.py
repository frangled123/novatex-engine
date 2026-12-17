#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Rotate retained LuaLaTeX, the #56 CLI and an opt-in CLI on the same revisions."""

import argparse
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
import itertools
import json
from pathlib import Path
import subprocess
import sys
import time

if __package__:
    from . import check_stable as st, live_rss
else:
    import check_stable as st
    import live_rss

bench, daily, require = st.bench, st.daily, st.require
BASELINE = "400490807e1856102ba171ff8b488d99a8384565e4963e4ddbfccb360cd4463c"
MODES = ("retained", "baseline", "current")
ORDERS = list(itertools.permutations(MODES))


def elapsed(start):
    return round(1000 * (time.perf_counter() - start), 3)


def history(case, runs):
    if case == "simple":
        for label, files, _ in daily.plain(runs):
            yield label, files
    elif case == "session":
        yield from st.trace(runs)
    elif case == "math":
        yield from st.math_trace(runs)
    elif case == "canopy":
        yield from daily.canopy.revisions()
    else:
        if __package__:
            from . import check_reservoir
        else:
            import check_reservoir
        yield from check_reservoir.revisions()


class Client:
    def __init__(self, program, source, output, session, overlap, *, env=None, strict=False, engine=None):
        self.output = output
        self.session = session
        self.env = bench.ENV if env is None else env
        self.strict = strict
        self.process = None
        self.cmd = [sys.executable, "-I", Path(__file__).with_name("trace_preview.py").absolute(),
                    "--receipts", program, source / "main.tex", "--output", output,
                    "--full" if strict else "--preview"]
        if engine:
            self.cmd.extend(["--engine-session", engine])
        if session:
            self.cmd.append("--stable-session")
        if overlap:
            self.cmd.append("--overlap-checks")

    def close(self):
        if self.process is None:
            return 0
        start = time.perf_counter()
        p, self.process = self.process, None
        try:
            p.stdin.close()
            require(p.wait(timeout=30) == 0, "CLI exited unsuccessfully")
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            p.stdout.close()
        return elapsed(start)

    def request(self, pool, seq, label, *, monitor=True):
        if label == "corrupt-aux":
            aux, = (self.output / ".novatex").rglob("*.aux")
            aux.write_bytes(br"\input{absent}")
        if label == "corrupt-draft":
            (self.output / ".novatex/preview.pdf").write_bytes(b"not a PDF")
        if monitor is True:
            monitor = live_rss.Monitor()
        start = time.perf_counter()
        if self.process is None:
            self.process = subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            env=self.env, stderr=subprocess.DEVNULL)
        p = self.process
        if self.session:
            p.stdin.write(f"{seq}\n".encode())
            p.stdin.flush()
        future = pool.submit(p.stdout.readline)
        while not future.done():
            if monitor:
                monitor.sample(p)
            if time.perf_counter() - start > 240:
                p.kill()
                raise TimeoutError("Missing preview response")
            try:
                future.result(timeout=0.05)
            except FutureTimeout:
                pass
        if not self.session:
            self.close()
        wall = elapsed(start)
        row = json.loads(future.result())
        require(row.get("seq", seq) == seq and row["status"] == ("verified" if self.strict else "unverified")
                and row["verified"] is self.strict, "Missing or wrong CLI response")
        path = self.output / row["output"]
        require(row["sha256"] == daily.build_twins.sha(path), "Published bytes changed")
        row.update(ms=wall, peak_rss_kib=monitor.report()["sampled_max_rss_sum_kib"] if monitor else None)
        return row, path


def original(engine, folder, files):
    start = time.perf_counter()
    row = {}
    bench.compile_project(engine, folder, row, bench.auxiliary_state(folder) or None)
    row["ms"] = elapsed(start)
    row["aux"] = {"main" + ext: h for ext, h in row["aux"].items()}
    row["generated"] = {p.relative_to(folder).as_posix(): daily.build_twins.sha(p)
                        for p in folder.rglob("*") if p.is_file()
                        and p.relative_to(folder).as_posix() not in files
                        and p.name not in ("main.pdf", "main.log", "main.fls")}
    text = (folder / "main.log").read_text(errors="replace")
    row["warnings"] = [s for s in text.splitlines() if "Warning:" in s or "Underfull " in s]
    return row, folder / "main.pdf"


def summarize(report):
    report["totals_ms"] = {k: round(report["exit_ms"].get(k, 0) +
                                    sum(r["builds"][k]["ms"] for r in report["rows"]), 3) for k in MODES}
    for label in ("edit", "unchanged"):
        rows = [r["builds"] for r in report["rows"] if r["label"] == label]
        if not rows:
            continue
        data = report[label] = {k: bench.summary([r[k] for r in rows]) for k in MODES}
        for base in ("retained", "baseline"):
            pairs = [(r[base], r["current"]) for r in rows]
            data[base + "_over_current"] = daily.bench_experiment.ratio(pairs)
            data[base + "_minus_current"] = bench.measurements.paired_summary(pairs)


def run(args):
    require(daily.build_twins.sha(args.baseline) == BASELINE, "Expected the #56 CLI archive")
    base = daily.build_twins.destination(args.output)
    current = base / "current.pyz"
    daily.package_preview.manage("build", current)
    engine = bench.executable("lualatex")
    source = base / "input"
    clients = {k: Client(p, source, base / k, args.case in ("session", "math"), k == "current")
               for k, p in (("baseline", args.baseline.resolve()), ("current", current))}
    report = dict(checked=False, rows=[], case=args.case, baseline=BASELINE, exit_ms={},
                  cli=daily.build_twins.sha(current), host=bench.measurements.host(),
                  rss="retained: maximum engine HWM, CLI: sampled 50 ms tree sum (shared pages repeated)")
    counts = {}
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            for i, (label, files) in enumerate(history(args.case, args.runs)):
                # Rotate each repeated population independently of intervening cache hits.
                offset = counts.get(label, 0) if label in ("edit", "unchanged") else i
                counts[label] = offset + 1
                order = ORDERS[offset % len(ORDERS)]
                item = dict(label=label, order=order, builds={}, **daily.bench_edits.identify(files))
                report["rows"].append(item)
                revision = bench.measurements.digest(sorted(item["source_sha256"].items()))
                st.stage(source, files)
                st.stage(base / "retained", files)
                proofs = {}
                for key in order:
                    if key == "retained":
                        row, path = original(engine, base / key, files)
                    else:
                        row, path = clients[key].request(pool, i+1, label)
                        require(row["revision"] == revision, "Different source revision")
                    item["builds"][key] = row
                    proofs[key] = dict(daily.check_pdf(path), aux=row["aux"], generated=row["generated"],
                                       warnings=row["warnings"])
                ref = proofs["retained"]
                item["differences"] = {k: bench.differences(ref, proofs[k]) +
                                       [f for f in ("glyphs", "generated", "warnings") if ref[f] != proofs[k][f]]
                                       for k in clients}
                require(not any(item["differences"].values()), str(item["differences"]))
                print(i, label, [item["builds"][k]["ms"] for k in MODES], flush=True)
        for k, client in clients.items():
            report["exit_ms"][k] = client.close()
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
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--case", choices=("simple", "session", "math", "canopy", "holdout"), required=True)
    cli.add_argument("--runs", type=int, default=30)
    options = cli.parse_args()
    if not 1 <= options.runs <= 100:
        cli.error("Choose 1..100 actual edits")
    run(options)
