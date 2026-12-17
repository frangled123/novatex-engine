#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Same-host O2 delivery. Keep failed attempts and every phase of both reversed blocks."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile
from time import monotonic_ns as clock

if __package__:
    from . import checkpoint, checkpoint_results as plan, v2_benchmark as previous, verify_checkpoint as verify
else:
    import checkpoint
    import checkpoint_results as plan
    import v2_benchmark as previous
    import verify_checkpoint as verify

v, g, need = verify.v, verify.g, verify.need


def bodies(command, folder, env, stem, files):
    result = v.study.execute(command, folder, env | {"NOVATEX_TOKEN_BODIES": "1"}, stem)
    need(b"NovaTeX span fallback" not in result[1] and b"NVSPAN " not in result[1],
         "Wrong token measurement mode")
    return result


def native(setup, trees, runner, variant, directory, root, entry, files, ref, row):
    arm = row["arm"]
    target = root/(arm+".pdf")
    cfg = dict(setup, publication=lambda p: previous.publish(p, target))
    if arm == "ABCD":
        cfg.update(stock=variant/"novatex-v2", session=runner)
    elif arm != "stock":
        cfg.update(stock=directory/"checkpoint")
        if arm in ("resume", "both"):
            cfg.update(executor=runner)
        elif arm == "bodies":
            cfg.update(executor=bodies)
        else:
            need(arm == "disabled", "Unknown engine")
    v.study.trial(cfg, trees, root/arm, {"entry": entry}, files, row, ref)
    need(g.sha(target) == row["pdf_sha256"], "Wrong publication")
    if arm in ("resume", "both"):
        need(not any("spans" in s or "execution" in s for s in row["samples"]), "Probed build")
        row["idle"] = runner.resident()
        row["state"] = row["idle"]["Pss"]*1024
    elif arm == "ABCD":
        row["state"] = runner.resident_bytes()


def request(group, block, phase, arm, root, setup, trees, entry, files, ref, runner, engines):
    directory, variant, tool = engines
    row = dict(key=group["id"], arm=arm, phase=phase, block=block, mode="B", write_order=[],
               revision=g.corpus.revision(files), state=0)
    start = clock()
    try:
        if arm in plan.EXTERNAL:
            previous.external(tool, trees.arms["B"], root/arm, entry, files, setup, trees, row,
                              ref, root/(arm+".pdf"), False)
        else:
            native(setup, trees, runner, variant, directory, root, entry, files, ref, row)
        row["outcome"] = "ok"
        need(g.sha(root/(arm+".pdf")) == row["pdf_sha256"], "Changed publication")
        row["evidence"] = v.common.check.evidence(row)
        row["final_read"] = row["samples"][-1]["order"]
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        row["ns"] = row.get("ns", clock()-start)
        reason = verify.diagnosis(exc, root/arm, Path(entry).stem)
        if reason == "unclassified":
            reason = "difference" if row.get("differences") else "failed"
        row["outcome"] = reason
        print("Diagnostic", group["id"], arm, str(exc)[-240:], flush=True)
    need(ref is not None or row["outcome"] != "ok", "Passed a rejected clean control")
    samples = row.get("samples", [])
    row.update(rss=max((s["rss"] for s in samples), default=0),
               guard_ns=sum(s.get("guard", 0) for s in samples),
               resumed=sum(bool(s.get("resume")) for s in samples),
               reasons=[s["reason"] for s in samples if "reason" in s],
               repeat_ns=sum(s["ns"] for s in samples[1:]))
    return {k: row[k] for k in ("key", "arm", "phase", "block", "revision", "outcome", "ns", "passes",
                "bytes", "rss", "guard_ns", "repeat_ns", "resumed", "reasons", "state", "idle",
                "pages", "evidence", "differences", "final_read", "write_order", "pdf_sha256",
                "generated", "warnings", "outputs", "visual") if k in row}


def block(work, setup, trees, engines, group, entry, pair, refs, number):
    directory, _, tool = engines
    times = group.setdefault("overhead", {})[str(number)] = {}
    with tempfile.TemporaryDirectory(dir=work) as tmp, ExitStack() as stack:
        root = Path(tmp)
        sessions = {}
        failed = set()
        try:
            for i, (phase, order) in enumerate(zip(plan.PHASES, plan.schedule(group["index"], number))):
                if not refs and i:
                    break
                actual = {}
                for arm in order:
                    if arm in failed:
                        continue
                    if arm not in times:
                        begin = clock()
                        if arm == "ABCD":
                            sessions[arm] = stack.enter_context(v.v2_state.Session("ABCD"))
                        if arm in ("both", "resume"):
                            sessions[arm] = stack.enter_context(checkpoint.Executor(
                                directory, setup["stock"], bodies=arm == "both"))
                        times[arm] = dict(open=clock()-begin)
                    row = request(group, number, phase, arm, root, setup, trees, entry,
                                  pair[i % 2], refs[i % 2] if refs else None,
                                  sessions.get(arm), engines)
                    actual[arm] = row
                    group["rows"].append(row)
                    if row["outcome"] != "ok":
                        failed.add(arm)
                if refs:
                    old = actual["stock"]
                    need(old["outcome"] == "ok", "Failed retained original")
                    for arm, row in actual.items():
                        if row["outcome"] != "ok":
                            continue
                        if arm in plan.EXTERNAL:
                            # Only final-pass recorder data is available for
                            # external commands. Never impute earlier reads.
                            if (old["final_read"] != row["final_read"] or
                                    old["write_order"] != row["write_order"] or
                                    old["passes"] != row["passes"]):
                                # Keep measuring subsequent revisions when the delivered PDF
                                # passed but the observer cannot verify an equivalent trace.
                                row["outcome"] = "external-trace"
                        elif old["evidence"] != row["evidence"]:
                            row["outcome"] = "native-trace"
                            failed.add(arm)
                print(group["id"], number, phase, [(a, r["outcome"], round(r["ns"]/1e6, 1),
                      r["resumed"]) for a, r in actual.items()], flush=True)
        finally:
            for arm, runner in sessions.items():
                before = clock()
                runner.close()
                times[arm]["close"] = clock()-before
            # A Linux subreaper can inherit orphaned external snapshots. Limit
            # waits to identified holders of these two private directories.
            holders = [pid for arm in plan.EXTERNAL
                       for pid, _ in g.base.snapshot_processes(root/arm, setup["stock"])]
            for arm, elapsed in previous.release(tool, trees.arms["B"], root, entry, setup["stock"]).items():
                times[arm]["close"] = elapsed
            for pid in holders:
                try:
                    os.waitpid(pid, 0)
                except ChildProcessError:
                    pass


def run(args):
    directory, variant, twins = (p.resolve() for p in (args.checkpoint, args.variant, args.twins))
    tested = verify.build.verify(twins, directory)
    v2 = v.build_v2.verify(twins, variant)
    need(not v2["audit"] and not tested["audit"] and
         v2["inputs"]["reference"] == tested["inputs"]["reference"], "Need matched ordinary engines")
    out = verify.build.native.destination(args.output)
    report = dict(engine=tested, v2=v2, external=g.base.PACKAGE,
                  arch=platform.machine(), groups=[], finished=False)

    def save():
        f = out/"pending.json"
        f.write_text(json.dumps(report, separators=(",", ":")))
        os.replace(f, out/"measurements.json")

    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            need(tested["inputs"]["reference"] == g.sha(setup["stock"]), "Reference changed")
            tool = verify.controls.dep.existing(work, trees.arms["B"], setup["stock"], args.tenkana)
            report["trees"] = trees.indexes
            report["format"] = setup["format"]
            projects = [verify.corpus.notebook(), *verify.controls.trajectories(args),
                        *verify.corpus.frozen(args.docs), *verify.corpus.supplement(args.docs, args.ams)]
            for index, (key, kind, entry, versions) in enumerate(projects):
                if args.only and key not in args.only:
                    continue
                seed = versions[0][1]
                edit = next(data for _, data in versions if data != seed)
                pair = [seed, edit]
                data = dict(id=key, index=index, group=kind, rows=[], completed=False)
                report["groups"].append(data)
                refs = previous.clean_references(setup, trees, entry, pair, work, data)
                for number in range(2 if refs else 1):
                    block(work, setup, trees, (directory, variant, tool), data, entry, pair, refs, number)
                    save()
                data["completed"] = True
                save()
            need(not args.only or set(args.only) == {p["id"] for p in report["groups"]}, "Missing selection")
            need(tested == verify.build.verify(twins, directory) and
                 v2 == v.build_v2.verify(twins, variant) and
                 g.sha(Path(tool[0])) == g.base.PACKAGE, "Binary changed")
        report["finished"] = True
    finally:
        save()


if __name__ == "__main__":
    parser = v.lab.arguments()
    for option in ("variant", "checkpoint", "tenkana", "ams"):
        parser.add_argument("--"+option, required=True, type=Path)
    parser.add_argument("--only", action="append")
    run(parser.parse_args())
