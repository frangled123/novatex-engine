#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Serial paired complete deliveries. No engine probes on these builds."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile
from time import monotonic_ns as clock

if __package__:
    from . import checkpoint_benchmark as old, delivery_plan as plan, delivery_corpus as corpus
    from . import v2_controls as cache
else:
    import checkpoint_benchmark as old
    import delivery_plan as plan
    import delivery_corpus as corpus
    import v2_controls as cache

v, g, need = old.v, old.g, old.need
review = corpus.review
prior = old.previous
cp = review.continuation


class InitOnly(cp.Startup):
    """Leave initialization and the macro path on, disable body acquisition in C."""
    def launch(self, command, folder, env):
        super().launch(command, folder, dict(env, NOVATEX_NO_DOCUMENT_HOLDERS="1"))


def start(arm, stack, setup, binaries):
    if arm in ("stock", "off", *plan.EXTERNAL):
        return None
    if arm in ("C", "oldC"):
        return old.bodies
    if arm.startswith("old"):
        kind = old.checkpoint.Executor
    elif arm == "BC":
        kind = InitOnly
    else:
        kind = cp.Startup if "B" in arm else cp.Project
    return stack.enter_context(kind(binaries[int(not arm.startswith("old"))], setup["stock"], bodies="C" in arm))


def request(group, block, phase, arm, root, setup, trees, entry, files, ref, runner, binaries):
    directory = binaries[int(not arm.startswith("old"))]
    target, live = root/(arm+".pdf"), root/arm
    row = dict(key=group["id"], arm=arm, phase=phase, block=block, mode="B", write_order=[],
               revision=g.corpus.revision(files), state=0)
    def publish(path):
        then = clock()
        need(all((path.parent/name).read_bytes() == data for name, data in files.items()),
             "Unstable staged source")
        text = path.with_suffix(".log").read_text(errors="replace")
        if issue := g.bench.BAD.search(text):
            raise RuntimeError(text[issue.start():].splitlines()[0])
        prior.publish(path, target)
        row["publish_ns"] = clock()-then
    before = clock()
    try:
        if arm in plan.EXTERNAL:
            prior.external(binaries[2], binaries[3], live, entry, files, setup, trees, row, ref, target, False)
        else:
            cfg = dict(setup, publication=publish)
            if arm != "stock":
                cfg["stock"] = directory/"checkpoint"
            if runner:
                cfg.update(executor=runner)
            v.study.trial(cfg, trees, live, {"entry": entry}, files, row, ref)
            need(not any(("spans" in s or "runs" in s or "execution" in s) for s in row["samples"]),
                 "Instrumentation in timing binary")
            if hasattr(runner, "resident"):
                row["idle"] = runner.resident()
                row["state"] = row["idle"]["Pss"]*1024
        row["published"] = g.sha(target)
        need(row["published"] == row["pdf_sha256"], "Publication mismatch")
        row["evidence"] = v.common.check.evidence(row)
        row["final_read"] = row["samples"][-1]["order"]
        retain = arm == "stock" and setup.get("receipts", False)
        if retain:
            row["inventory"] = row["raw_resources"]
            row["all_reads"] = [s["order"] for s in row["samples"]]
        if isinstance(trees, cache.EmptyCache):
            record = trees.record(live, entry, row, retain=retain)
            row["evidence"] = record["proof"]
            row["stamps"] = record["stamps"]
        row["outcome"] = "ok"
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        row.setdefault("ns", clock()-before)
        reason = old.verify.diagnosis(exc, live, Path(entry).stem)
        if reason == "unclassified":
            reason = "difference" if row.get("differences") else "failed"
        row["outcome"] = reason
        print("Diagnostic", group["id"], arm, str(exc)[-220:], flush=True)
    samples = row.get("samples", [])
    row.update(rss=max((s["rss"] for s in samples), default=0),
               guard_ns=sum(s.get("guard", 0) for s in samples),
               passes_detail=[[s["ns"], "initial" if (s.get("boundary") or {}).get("initial")
                               else "body" if s.get("resume") else "full",
                               s.get("reason") or s.get("retired") if not s.get("resume") else None]
                              for s in samples],
               repeat_ns=sum(s["ns"] for s in samples[1:]))
    if setup.get("account_wall"):
        row["request_ns"] = clock()-before
    return {k: row[k] for k in ("key", "arm", "phase", "block", "revision", "outcome", "ns", "passes", "request_ns",
                "bytes", "rss", "guard_ns", "repeat_ns", "passes_detail", "state", "idle", "publish_ns",
                "pages", "evidence", "differences", "final_read", "write_order", "pdf_sha256",
                "published", "stamps", "generated", "warnings", "outputs", "visual", "all_reads",
                "inventory") if k in row}


def references(work, setup, trees, entry, versions, group):
    found = []
    for index, (_, files) in enumerate(versions):
        row = dict(mode="B", write_order=[])
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            try:
                proof = v.study.trial(setup, trees, Path(tmp), {"entry": entry}, files, row)
            except RuntimeError as exc:
                why = old.verify.diagnosis(exc, Path(tmp), Path(entry).stem)
                need(not index and why != "unclassified", "Unexpected reference failure "+why)
                group["reference_failure"] = why
                return []
        found.append(proof)
        group.setdefault("references", []).append([g.corpus.revision(files), row["pages"], row["ns"],
                                                    row["visual"], row["pdf_sha256"]])
    need(len(found) == 4 and len({s[3] for s in group["references"]}) == 4,
         "All timed revisions must differ visibly")
    return found


def release(root, entry, env, stock, tool, sessions, times):
    # Release the complete set, including terminal external holders.
    for arm, session in sessions.items():
        if hasattr(session, "close"):
            before = clock()
            session.close()
            times[arm]["close"] = clock()-before
    holders = [pid for arm in plan.EXTERNAL if (root/arm).is_dir()
               for pid, _ in g.base.snapshot_processes(root/arm, stock)]
    for arm, ns in prior.release(tool, env, root, entry, stock).items():
        times[arm]["close"] = ns
    for pid in holders:
        try:
            os.waitpid(pid, 0)
        except ChildProcessError:
            pass


def block(work, setup, trees, binaries, group, entry, versions, refs, number):
    times = group.setdefault("overhead", {})[str(number)] = {}
    sessions, failed = {}, set()
    with tempfile.TemporaryDirectory(dir=work) as tmp, ExitStack() as stack:
        root = Path(tmp)
        try:
            for i, order in enumerate(plan.schedule(group["index"], number)):
                if i and not refs:
                    break
                rows = []
                for arm in order:
                    if arm in failed:
                        continue
                    if arm not in times:
                        before = clock()
                        sessions[arm] = start(arm, stack, setup, binaries)
                        times[arm] = dict(open=clock()-before, close=0)
                    row = request(group, number, plan.PHASES[i], arm, root, setup, trees, entry,
                                  versions[i][1], refs[i] if refs else None, sessions[arm], binaries)
                    rows.append(row)
                    group["rows"].append(row)
                    if row["outcome"] != "ok":
                        failed.add(arm)
                stock, = [r for r in rows if r["arm"] == "stock"]
                for row in rows:
                    if row["arm"] in plan.EXTERNAL and row["outcome"] == "ok" and refs:
                        row["outcome"] = plan.qualification(stock, row)
                print(group["id"], number, plan.PHASES[i], [(r["arm"], r["outcome"],
                      round(r["ns"]/1e6)) for r in rows], flush=True)
                plan.verified(rows, failed=not refs)
                if not refs:
                    need(group["reference_failure"] == stock["outcome"], "Changed initial diagnosis")
        finally:
            release(root, entry, binaries[3], setup["stock"], binaries[2], sessions, times)


def cold(work, setup, trees, binaries, group, entry, files):
    original = trees.arms["B"]
    fresh = work/"empty"
    warm, _, _ = cache.clean(setup, trees, work, entry, files)
    trees.arms["B"] = dict(original, TEXMFVAR=str(fresh), TEXMFCACHE=str(fresh),
                           XDG_CACHE_HOME=str(fresh))
    try:
        fresh.mkdir()
        ref, order, proof = cache.clean(setup, cache.EmptyCache(trees, fresh), work, entry, files)
        g.check_warmup(warm, ref)
        v.lab.reset(fresh)
        group.update(cold=True, references=[[g.corpus.revision(files), len(ref[0]["pages"])]], overhead={})
        for number in (0, 1):
            rows = []
            times = group["overhead"][str(number)] = {}
            for arm in plan.schedule(group["index"], number, plan.COLD)[0]:
                fresh.mkdir()
                with tempfile.TemporaryDirectory(dir=work) as tmp, ExitStack() as stack:
                    before = clock()
                    runner = start(arm, stack, setup, binaries)
                    times[arm] = dict(open=clock()-before, close=0)
                    view = cache.EmptyCache(trees, fresh)
                    row = request(group, number, "first", arm, Path(tmp), setup, view, entry, files, ref,
                                  runner, binaries)
                    if hasattr(runner, "close"):
                        before = clock()
                        runner.close()
                        times[arm]["close"] = clock()-before
                    rows.append(row)
                    group["rows"].append(row)
                    need(row["outcome"] == "ok" and row["evidence"] == proof["proof"] and
                         row["final_read"] == order[-1], "Different cold evidence")
                    print("empty", group["id"], number, arm, round(row["ns"]/1e6), flush=True)
                v.lab.reset(fresh)
            plan.verified(rows)
    finally:
        trees.arms["B"] = original


def run(args):
    directory, legacy, twins = (p.resolve() for p in (args.checkpoint, args.legacy, args.twins))
    before = review.build.verify(twins, directory)
    earlier = old.verify.build.verify(twins, legacy)
    need(not before["audit"] and not earlier["audit"] and before["ledger"] == earlier["ledger"]
         and before["inputs"]["reference"] == earlier["inputs"]["reference"], "Unmatched O2 engines")
    out = review.build.native.destination(args.output)
    report = dict(engine=before, legacy=earlier, external=g.base.PACKAGE, arch=platform.machine(),
                  groups=[], cold=args.cold, finished=False)

    def save():
        tmp = out/"pending.json"
        tmp.write_text(json.dumps(report, separators=(",", ":")))
        os.replace(tmp, out/"measurements.json")

    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            need(before["inputs"]["reference"] == g.sha(setup["stock"]), "Changed stock")
            report.update(trees=trees.indexes, format=setup["format"])
            external_env = plan.external_environment(trees.arms["B"], work)
            tool = old.verify.controls.dep.existing(work, external_env, setup["stock"], args.tenkana)
            binaries = (legacy, directory, tool, external_env)
            for index, (key, kind, entry, versions, _) in enumerate(corpus.versions(args)):
                if args.only and key not in args.only:
                    continue
                group = dict(id=key, index=index, group=kind, rows=[], completed=False,
                             edits=[s[0] for s in versions])
                report["groups"].append(group)
                if args.cold:
                    cold(work, setup, trees, binaries, group, entry, versions[0][1])
                else:
                    refs = references(work, setup, trees, entry, versions, group)
                    for number in range(2 if refs else 1):
                        block(work, setup, trees, binaries, group, entry, versions, refs, number)
                        save()
                need(not (work/"cache"/"tenkana").exists(), "External controller in font cache")
                group["completed"] = True
                save()
            need(not args.only or set(args.only) == {g["id"] for g in report["groups"]}, "Missing selection")
            need(before == review.build.verify(twins, directory) and
                 earlier == old.verify.build.verify(twins, legacy) and
                 g.sha(Path(tool[0])) == g.base.PACKAGE, "Binary drift")
        report.update(finished=True, isolated=True)
    finally:
        save()


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.description = __doc__
    for key in ("legacy", "checkpoint", "ams", "tenkana"):
        parser.add_argument("--"+key, type=Path, required=True)
    parser.add_argument("--cold", action="store_true")
    parser.add_argument("--only", action="append")
    run(parser.parse_args())
