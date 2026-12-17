#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compare stock and inactive/active diagnostics on the two frozen revisions."""

import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time

if __package__:
    from . import build_lua_trace as build, lua_trace as trace, review_general as g
else:
    import build_lua_trace as build
    import lua_trace as trace
    import review_general as g

need = trace.need
clock = time.monotonic_ns


def verify(twins, probe):
    _, info = build.check_twins.verify_install(twins)
    stamp = json.loads((probe / "trace.json").read_text())
    settings, configs = build.native.runtime(twins, create=False)
    need(info["optimization"] == "O2" and configs == info["texmf_cnf_sha256"]
         and stamp["format"] == info["format_sha256"]
         and stamp["reference"] == g.sha(twins / "bin/luahbtex")
         and stamp["diagnostic"] == g.sha(probe / "diagnostic") != stamp["reference"]
         and stamp["builder"] == g.sha(Path(build.__file__))
         and stamp["header"] == g.sha(build.HEADER), "Changed diagnostic or reference")
    return settings, stamp


def trial(setup, row, folder, entry, files, ref):
    mode = row["mode"]
    env = setup["env"]
    if mode == "on":
        env = dict(env, NOVATEX_LUA_TRACE="1")
    executable = setup["probe"] if mode in ("on", "off") else setup["stock"]
    stem = Path(entry).stem
    buffers = []
    samples = row["samples"] = []

    def invoke(cmd):
        command = [cmd[0], "--progname=lualatex", "--fmt=lualatex", *cmd[1:]]
        start = clock()
        p = subprocess.run(command, cwd=folder, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=240)
        end = clock()
        samples.append(dict(ns=end-start))
        if p.returncode:
            raise RuntimeError(p.stdout[-800:].decode(errors="replace"))
        # Preserve this pass's recorder before it is replaced. No hashing, trace
        # decoding or PDF inspection inside the measured interval.
        fls = (folder / (stem + ".fls")).read_bytes()
        buffers.append((p.stderr, fls, end, clock()-end))
        return p.stdout

    g.stage(folder, files, False)
    with g.writes(folder, row):
        start = clock()
        g.original(executable, folder, entry, mode, row, invoke, control=False)
        row["ns"] = buffers[-1][2] - start - sum(b[3] for b in buffers[:-1])
    need(row["ns"] >= sum(s["ns"] for s in samples) and len(samples) == row["passes"], "Clock")
    for sample, (err, fls, _, _) in zip(samples, buffers):
        inputs = trace.inputs(fls, folder)
        need(setup.setdefault("inputs", inputs) == inputs, "Startup dependency changed")
        sample["recorder"] = trace.digest([line.replace(os.fsencode(folder), b".").hex()
                                          for line in fls.splitlines() if line.startswith(b"INPUT ")])
        if mode == "on":
            result = trace.account(err, inputs)
            need(result["total"] <= sample["ns"], "Trace longer than process")
            need(setup.setdefault("structure", result["structure"]) == result["structure"],
                 "Different call sequence")
            sample["trace"] = result
        else:
            need(b"NV14 " not in err, "Trace active in control")
    g.recorded(folder, stem, files, setup["stamp"]["format"], row)
    row["outputs"] = g.output_counts(row, stem+".pdf")
    proof = g.inspect(folder / (stem+".pdf"), row, ref, "ordinary")
    need(not row.get("differences"), f"Delivery mismatch {row.get('differences')}")
    return proof


def history(setup, work, project, index, versions, rows):
    key = project["id"]
    entry = project["entry"]
    refs, stopped, orders = [], set(), {}
    warm = None
    schedule = [("warm", -1, 0), ("clean", -1, 0), ("clean", -1, 1)]
    for repeat in range(3):
        modes = ["stock", "off", "on"][::(-1 if index % 2 else 1)]
        for mode in modes[repeat:] + modes[:repeat]:
            schedule.extend([(mode, repeat, 0), (mode, repeat, 1)])
    for mode, repeat, revision in schedule:
        step, files = versions[revision]
        row = dict(mode=mode, repeat=repeat, revision=step["sha256"], edit=step["edit"])
        rows.append(row)
        if mode in stopped or "clean" in stopped:
            row.update(outcome="blocked")
            continue
        folder = work / (mode + str(revision if repeat < 0 else repeat))
        try:
            proof = trial(setup, row, folder, entry, files, refs[revision] if repeat >= 0 else None)
            if mode == "warm":
                warm = proof
            elif mode == "clean":
                if not revision:
                    g.check_warmup(warm, proof)
                    row["warmup_changed"] = warm[2] != proof[2]
                else:
                    need(rows[1]["visual"] != row["visual"], "Invisible change")
                refs.append(proof)
            else:
                seq = [s["recorder"] for s in row["samples"]]
                need(orders.setdefault(revision, seq) == seq, "Different per-pass recorder order")
            row["outcome"] = "ok"
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            row.update(error=str(exc)[-1200:], outcome=g.classify_error(exc, mode))
            stopped.add("clean" if repeat < 0 else mode)
        print(key, step["edit"], repeat, mode, row["outcome"], row.get("passes"),
              round(row.get("ns", 0)/1e6), row.get("error", "")[-150:], flush=True)


def run(args):
    need(sys.platform == "linux" and platform.machine() == "x86_64" and os.getuid() != 0,
         "Unprivileged Linux x86-64 only")
    twins, probe = args.twins.resolve(), args.probe.resolve()
    settings, stamp = verify(twins, probe)
    projects = g.corpus.register()["projects"]
    root = build.native.destination(args.output)
    report = dict(stamp=stamp, plan=g.corpus.PIN, group=args.group, results={}, finished=False,
                  driver=g.sha(Path(__file__)), parser=g.sha(Path(trace.__file__)),
                  host=g.bench.measurements.host(), readers=g.bench.pdf_semantics.VERSIONS)
    saved = g.bench.ENV.copy()
    output = root / "report.json"
    try:
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            setup = dict(env=g.base.local_env(Path(tmp), settings), stamp=stamp,
                         stock=twins / "bin/luahbtex", probe=probe / "diagnostic")
            g.bench.ENV.clear()
            g.bench.ENV.update(setup["env"])
            for index, p in enumerate(projects):
                if p["group"] != args.group:
                    continue
                result = report["results"][p["id"]] = dict(rows=[])
                try:
                    versions = g.corpus.histories(p, args.docs, args.dist)[:2]
                except (ValueError, OSError) as exc:
                    result["unavailable"] = str(exc)
                    continue
                with tempfile.TemporaryDirectory(dir=tmp) as d:
                    history(setup, Path(d), p, index, versions, result["rows"])
                report["inputs"] = setup.get("inputs")
                output.write_text(json.dumps(report))
        need(verify(twins, probe) == (settings, stamp), "Runtime changed")
        report["finished"] = True
    finally:
        g.bench.ENV.clear()
        g.bench.ENV.update(saved)
        output.write_text(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for item in ("twins", "probe", "docs", "dist", "output"):
        parser.add_argument("--" + item, type=Path, required=True)
    parser.add_argument("--group", choices=["study", "holdout"], required=True)
    run(parser.parse_args())
