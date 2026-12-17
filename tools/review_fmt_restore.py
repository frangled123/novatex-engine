#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Private serial Linux study. Use the same indexed trees for every executable."""

import argparse
import gzip
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

if __package__:
    from . import build_fmt_restore as build, check_nodes, check_tokens, review_texmf as study
    from . import check_fmt_restore as check
else:
    import build_fmt_restore as build
    import check_nodes
    import check_tokens
    import review_texmf as study
    import check_fmt_restore as check

g, need, digest = study.g, study.need, study.digest
KEY = "NOVATEX_FMT_LEAVES"
FIXTURES = build.ROOT/"benchmarks"


def command(exe):
    return [exe, "--progname=lualatex", "--fmt=lualatex", *g.base.TEX[1:]]


def invoke(exe, cwd, env, content, setting=None, *, key=KEY):
    (cwd/"main.tex").write_bytes(content)
    cfg = env.copy()
    if setting is not None:
        cfg[key] = setting
    result = subprocess.run(command(exe), env=cfg, cwd=cwd, capture_output=True,
                            stdin=subprocess.DEVNULL, timeout=120)
    if result.returncode < 0:
        raise RuntimeError(f"Signal {-result.returncode}")
    return result


def decode_tables(data, boundaries):
    """Reconstruct logical fields in Python from the original big-endian stream."""
    expected = bytearray()
    previous = 0
    for name, start, end, kind, leaves, first in boundaries:
        need(previous <= start < end <= len(data), "Tree span")
        previous = end
        cursor = start

        def read(count=1):
            nonlocal cursor
            need(cursor+4*count <= end, "Tree overrun")
            words = struct.unpack_from(f">{count}I", data, cursor)
            cursor += 4*count
            return words

        def save(*words):
            expected.extend(struct.pack(f"<{len(words)}I", *words))

        step, default, present = read(3)
        width = read()[0] if present else 0
        need(kind == width and (not present or width in (1, 2)), "Wrong sparse type")
        save(step, step, 0, default, 1, present, width)
        rows = 0
        for _ in range(128 if present else 0):
            high, = read()
            save(high)
            for _ in range(128 if high else 0):
                exists, = read()
                save(exists)
                if exists:
                    need(rows or cursor == first, "Leaf position")
                    save(*read(128*width))
                    rows += 1
        need(rows == leaves and cursor == end, "Sparse tree boundary")
    return expected


def inspect_format(work, env, setup, variant):
    with gzip.open(Path(env["TEXFORMATS"])/"lualatex.fmt", "rb") as stream:
        data = stream.read()
    reference = {}
    controls = {}
    for label, setting in (("stock", None), ("default", None), ("off", "0"),
                           ("on", "1"), ("unknown", "invalid")):
        binary = variant/("audit-stock" if label == "stock" else "audit-test")
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            cwd = Path(tmp)
            proc = invoke(binary, cwd, env, (FIXTURES/"cases/core.tex").read_bytes(), setting)
            need(proc.returncode == 0, str(proc.stderr[-300:])+str(proc.stdout[-300:]))
            lines = proc.stderr.decode(errors="replace").splitlines()
            reasons = [l for l in lines if "NovaTeX format fallback" in l]
            need(reasons == (["NovaTeX format fallback unknown-setting"] if label == "unknown" else []),
                 "Wrong selection reason")
            trees, calls = [], {}
            for line in lines:
                if line.startswith("NV16 tree "):
                    name, *fields = line.split()[2:]
                    trees.append([name, *map(int, fields)])
                if line.startswith("NV16 site "):
                    name, *fields = line.split()[2:]
                    current = calls.setdefault(name, [0, 0, 0])
                    calls[name] = [x+int(y) for x, y in zip(current, fields)]
            counts, = [list(map(int, l.split()[2:])) for l in lines if l.startswith("NV16 counts ")]
            need(trees and (cwd/"stream.bin").read_bytes() == data, "Format stream differs")
            state = (cwd/"tables.bin").read_bytes()
            need(state == decode_tables(data, trees), "Restored cells differ")
            pdf = (cwd/"main.pdf").read_bytes()
            if label == "stock":
                original = pdf
                reference.update(trees=trees, state=g.corpus.checksum(state), stream=g.corpus.checksum(data))
            need(trees == reference["trees"] and reference["state"] == g.corpus.checksum(state)
                 and g.base.layout.byte_difference(original, pdf) in ("identical", "xref-id-only"),
                 "Diagnostic mismatch")
            controls[label] = dict(calls=calls, counts=counts, reasons=reasons)
            print(label, counts, calls.get("undump_sa_tree"), flush=True)
    reference.update(controls=controls)
    # Derive cuts from the diagnostic records. The reader has no such offsets.
    first = next(t[-1] for t in reference["trees"] if t[-1])
    double = next(t[-1] for t in reference["trees"] if t[3] == 2 and t[-1])
    failures = {}
    for label, payload in (("magic", b"\0"*4 + data[4:]), ("scalar", data[:3]),
                           ("leaf", data[:first+1]), ("second", data[:double+6]),
                           ("late", data[:-1])):
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            cwd = Path(tmp)
            (cwd/"lualatex.fmt").write_bytes(gzip.compress(payload, compresslevel=1, mtime=0))
            for arm in (("stock", "off", "on") if label == "magic" else ("on",)):
                exe = setup["stock"] if arm == "stock" else variant/"candidate"
                setting = {"stock": None, "off": "0", "on": "1"}[arm]
                bad = invoke(exe, cwd, dict(env, TEXFORMATS=str(cwd)), b"\\relax\\end\n", setting)
                msg = b"Fatal format file error" if label == "magic" else b"Could not undump"
                need(bad.returncode == 1 and not (cwd/"main.pdf").exists()
                     and msg in bad.stdout+bad.stderr and b"fallback" not in bad.stderr,
                     f"{label} {arm} {bad.returncode} {bad.stderr[-200:]} {bad.stdout[-200:]}")
                failures[label+"-"+arm] = bad.returncode
    reference["failures"] = failures
    return reference


def clock_runs(work, env, variant):
    samples = []
    for order in check.orders(0):
        for arm in order:
            with tempfile.TemporaryDirectory(dir=work) as tmp:
                cwd = Path(tmp)
                binary = variant/("clock-stock" if arm == "stock" else "clock-test")
                proc = invoke(binary, cwd, env, (FIXTURES/"cases/core.tex").read_bytes(),
                              check.SETTINGS[arm])
                timing, = [l.split()[2:] for l in proc.stderr.splitlines() if l.startswith(b"NV16 clock ")]
                need(proc.returncode == 0 and b"fallback" not in proc.stderr
                     and (cwd/"main.pdf").is_file(), "Diagnostic failed")
                samples.append([arm, *map(int, timing)])
    return samples


def delivered(setup, trees, variant, live, project, files, arm, row, ref=None, *, key=KEY):
    row.update(mode="B", arm=arm, revision=g.corpus.revision(files), write_order=[])
    stock_env = trees.arms["B"]
    if arm != "stock":
        setup = dict(setup, stock=variant/"candidate")
    setting = check.SETTINGS.get(arm)
    if setting is not None:
        trees.arms["B"] = dict(stock_env, **{key: setting})
    try:
        proof = study.trial(setup, trees, live, project, files, row, ref)
    finally:
        trees.arms["B"] = stock_env
    need(row["write_order"] and len(row["samples"]) == row["passes"], "Missing pass or writes")
    row["evidence"] = check.evidence(row)
    row["status"] = "ok"
    return proof


def semantics(work, trees, setup, variant, *, key=KEY):
    fixtures = {
        "macros": {"main.tex": (check_tokens.FIXTURE/"order.tex").read_bytes()},
        "callbacks": {k: (check_nodes.FIXTURE/k).read_bytes() for k in ("main.tex", "observe.lua")},
        "writes": {"main.tex": (FIXTURES/"workloads/effects.tex").read_bytes()},
    }
    env = trees.arms["B"]
    result = {}
    for label, files in fixtures.items():
        ref = None
        for arm in ("stock", "default", "off", "on"):
            with tempfile.TemporaryDirectory(dir=work) as tmp:
                cwd, row = Path(tmp), {}
                proof = delivered(setup, trees, variant, cwd, {"entry": "main.tex"}, files, arm, row, ref,
                                  key=key)
                if arm == "stock":
                    ref = proof
                if label == "macros":
                    trace = check_tokens.expansion((cwd/"main.log").read_text())
                elif label == "callbacks":
                    trace = (cwd/"main.nodes").read_text()
                    check_nodes.trace_rows(trace)
                else:
                    trace = (cwd/"main.events").read_text()
                    need(trace == "survey\n"*row["passes"], "Lost side effect")
                evidence = digest([row["evidence"], trace])
                need(result.setdefault(label, evidence) == evidence, f"{label} changed for {arm}")
        print("Matched", label, flush=True)
    source = (check_tokens.FIXTURE/"error.tex").read_bytes()
    for arm in ("stock", "default", "off", "on"):
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            cwd = Path(tmp)
            exe = setup["stock"] if arm == "stock" else variant/"candidate"
            proc = invoke(exe, cwd, env, source, check.SETTINGS.get(arm), key=key)
            need(proc.returncode == 1 and not (cwd/"main.pdf").exists(), "Expected macro error")
            context = digest(check_tokens.context((cwd/"main.log").read_text(), source))
            need(result.setdefault("error", context) == context, "Different macro error")
    print("Matched nested error", flush=True)
    return result


def project_runs(work, setup, trees, variant, project, versions, index, record):
    live = work/"current"
    rows, refs, proofs = record["rows"], {}, {}
    key = project["id"]

    def trial(arm, phase, files, block, ref=None):
        row = dict(phase=phase, block=block, status="pending")
        rows.append(row)
        try:
            result = delivered(setup, trees, variant, live, project, files, arm, row, ref)
            if key == "long":
                need(row["pages"] == 24, "Missing long pages")
            if ref:
                need(proofs.setdefault(phase, row["evidence"]) == row["evidence"],
                     "Read or write order, passes, or output changed")
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
            row.update(status="failed", reason=str(exc)[-600:])
            raise
        finally:
            print(key, block, arm, phase, row["status"], round(row.get("ns", 0)/1e6), flush=True)
        return result

    def retire():
        # Keep one absolute path, retaining auxiliary files only within one arm.
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            live.rename(Path(tmp)/"done")

    for phase, files in [("warm", versions[0]), ("first", versions[0]), ("edit", versions[-1])]:
        if phase == "edit" and len(versions) == 1:
            break
        try:
            refs[phase] = trial("stock", phase, files, -1)
        except RuntimeError:
            reason = rows[-1]["reason"]
            if (key != "xiaoshan" or phase != "warm" or "Overfull \\vbox" not in reason
                    or not reason.endswith("at line 13")):
                raise
            print("Stopped at stock warmup", key, reason, flush=True)
            retire()
            return
        retire()
    g.check_warmup(refs["warm"], refs["first"])
    if len(versions) == 2:
        need(rows[1]["visual"] != rows[2]["visual"], "Invisible edit")
    for block, order in enumerate(check.orders(index)):
        for arm in order:
            trial(arm, "first", versions[0], block, refs["first"])
            trial(arm, "unchanged", versions[0], block, refs["first"])
            if len(versions) == 2:
                trial(arm, "edit", versions[1], block, refs["edit"])
            retire()


def measure(args, work, setup, trees, variant, report, save):
    projects = g.corpus.register()["projects"] + [dict(id="long", entry="main.tex")]
    report["projects"] = []
    for index, project in enumerate(projects):
        if project["id"] == "long":
            files = {"main.tex": (FIXTURES/"workloads/long.tex").read_bytes()}
            need(g.corpus.revision(files) == check.LONG, "Long manuscript changed")
            versions = [files]
        else:
            versions = [v for _, v in g.corpus.histories(project, args.docs, args.dist)[:2]]
        record = dict(id=project["id"], rows=[])
        report["projects"].append(record)
        project_runs(work, setup, trees, variant, project, versions, index, record)
        save()


def run(args):
    need(sys.platform == "linux" and os.getuid() != 0, "Non-root local Linux only")
    variant = args.variant.resolve()
    stamp = build.stamp(args.twins.resolve(), variant)
    need(stamp == json.loads((variant/"build.json").read_text()), "Changed executable or recipe")
    if args.group == "study":
        need(args.controls, "Run the controls first")
        gate = json.loads((args.controls/"report.json").read_text())
        check.check_gate(gate)
        need(stamp == gate["build"], "Not the checked executables")
    output = build.native.destination(args.output)
    report = dict(build=stamp, plan=g.corpus.PIN, tree=study.tree.TREE, finished=False)
    old = g.bench.ENV.copy()

    def save():
        (output/"report.json").write_text(json.dumps(report))

    try:
        with tempfile.TemporaryDirectory(dir=output) as tmp:
            work = Path(tmp)
            env, setup = study.runtime(args, work)
            trees = study.tree.Trees(env, work)
            report["paths"] = study.layout(trees)["B"]
            env = trees.arms["B"]
            need(KEY not in env and report["paths"] == [111, 77], "Expected indexed arm B")
            g.bench.ENV.clear()
            g.bench.ENV.update(env)
            if args.group == "controls":
                report["audit"] = inspect_format(work, env, setup, variant)
                save()
                report["clock"] = clock_runs(work, env, variant)
                save()
                report["semantics"] = semantics(work, trees, setup, variant)
            else:
                measure(args, work, setup, trees, variant, report, save)
            trees.finish()
            need(build.stamp(args.twins.resolve(), variant) == stamp, "Binaries changed")
            report["finished"] = True
    finally:
        g.bench.ENV.clear()
        g.bench.ENV.update(old)
        save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("twins", "probe", "variant", "docs", "dist", "output"):
        parser.add_argument("--"+key, type=Path, required=True)
    parser.add_argument("--group", choices=("controls", "study"), required=True)
    parser.add_argument("--controls", type=Path)
    run(parser.parse_args())
