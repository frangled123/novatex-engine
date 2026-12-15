#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Diagnostic replays only. Keep tracing and rollup scans out of the timed comparison."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import itertools
from pathlib import Path

if __package__:
    from . import lecture_edits as edits, lecture_memory as memory
else:
    import lecture_edits as edits
    import lecture_memory as memory

bp = edits.bp


def run(args):
    base, program, _, env, engines, _, _ = bp.setup(args, edits.BASELINE)
    engine = args.engine.resolve()
    trace = args.probe == "phases"
    source = base / "input"
    clients, monitors = {}, []
    for mode, archive in (("baseline", args.baseline.resolve()), ("current", program)):
        settings = dict(env, NOVATEX_PROBE_LOG=str(base / (mode + ".log"))) if trace else env
        client = clients[mode] = bp.ed.Client(archive, source, base / mode, True, True,
                                              env=settings, engine=engine)
        if mode == "current":
            client.cmd.append("--parallel-lookups")
        if trace:
            client.cmd[2] = Path(__file__).with_name("probe_edit.py").resolve()
    report = dict(checked=False, case=args.case, probe=args.probe, cli=bp.native.sha(program),
                  baseline=edits.BASELINE, rows=[], exit_ms={})
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            series = itertools.takewhile(lambda step: step[0] != "undo", edits.history(args.case, args.runs))
            for seq, (label, files) in enumerate(series, 1):
                retained = base / "retained"
                bp.st.stage(source, files)
                bp.st.stage(retained, files)
                paths, builds = {}, {}
                item = dict(label=label, builds=builds, **bp.daily.bench_edits.identify(files))
                report["rows"].append(item)
                for key in ("retained", *clients):
                    observer = False if trace else memory.Memory(engine / "bin/novatex")
                    if key == "retained":
                        ref = engines["reference"]
                        row, path = (bp.ed.original(ref, retained, files) if trace else
                                     memory.retained(pool, bp.ed, ref, retained, files, observer))
                    else:
                        client = clients[key]
                        row, path = client.request(pool, seq, label, monitor=observer)
                        if observer:
                            observer.sample(client.process)
                            row["idle"] = observer.samples[-1]
                    if observer:
                        row["memory"] = observer.report()
                        monitors.append((observer, row["memory"]))
                    builds[key], paths[key] = row, path
                    print(args.case, args.probe, label, key, row.get("engine_session"),
                          row.get("lookup_groups"), row.get("memory", {}).get("peaks_kib"), flush=True)
                diff = item["differences"] = bp.compare(builds, paths)
                bp.require(not any(diff.values()), str(diff))
        for key, client in clients.items():
            report["exit_ms"][key] = client.close()
        for observer, stats in monitors:
            stats["released"] = observer.released()
        report["checked"] = True
    finally:
        bp.bench.save_report(report, base / "probes.json")
        for client in clients.values():
            client.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for option in ("twins", "engine", "baseline", "output"):
        cli.add_argument("--" + option, type=Path, required=True)
    cli.add_argument("--case", choices=edits.CASES[:4], required=True)
    cli.add_argument("--probe", choices=("memory", "phases"), required=True)
    cli.add_argument("--runs", type=int, choices=range(1, 4), default=1)
    run(cli.parse_args())
