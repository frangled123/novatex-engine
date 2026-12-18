#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Use the previous delivery protocol with fixed O2 engines and their compile-out control."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile
from time import monotonic_ns as clock

if __package__:
    from . import build_arena as build, delivery_benchmark as delivery, arena_corpus as corpus
    from .arena_results import ARMS
else:
    import build_arena as build
    import delivery_benchmark as delivery
    import arena_corpus as corpus
    from arena_results import ARMS

v, g, need, plan = delivery.v, delivery.g, delivery.need, delivery.plan


class Joint(delivery.cp.Startup):
    def __call__(self, command, folder, env, stem, files):
        return super().__call__(command, folder, dict(env, NOVATEX_INFLATE="1"), stem, files)


def start(arm, stack, setup, engines):
    legacy, frames, engine, erased = engines
    if arm == "AB":
        return legacy, delivery.start(arm, stack, setup, (legacy, legacy))
    if arm in ("stock", "off", "erased"):
        return (erased if arm == "erased" else engine), None
    if arm in ("ABFSD", "newAB", "ABK", "ABKZ"):
        kind = Joint if arm == "ABKZ" else delivery.cp.Startup
        root = frames if arm == "ABFSD" else engine
        return root, stack.enter_context(kind(root, setup["stock"], bodies=arm != "newAB"))

    def core(command, folder, env, stem, files):
        if arm == "FSD":
            env = dict(env, NOVATEX_FRAME_MODE=arm)
        elif "Z" in arm:
            env = dict(env, NOVATEX_INFLATE="1")
        if arm == "Z":
            result = v.study.execute(command, folder, env, stem)
        else:
            result = delivery.old.bodies(command, folder, env, stem, files)
        need(not any(tag in result[1] for tag in (b"NVFRAME ", b"NVINFLATE ", b"NVARENA ")),
             "Audit counters in ordinary kernel")
        return result

    need(arm in ("FSD", "K", "Z", "KZ"), "Unknown arena mode")
    return (frames if arm == "FSD" else engine), core


def empty_reference(work, setup, trees, entry, files, group):
    cache = delivery.cache
    warm, _, _ = cache.clean(setup, trees, work, entry, files)
    fresh = work/"empty"
    trees.arms["B"] = dict(trees.arms["B"], TEXMFVAR=str(fresh), TEXMFCACHE=str(fresh),
                           XDG_CACHE_HOME=str(fresh))
    fresh.mkdir()
    ref, order, proof = cache.clean(setup, cache.EmptyCache(trees, fresh), work, entry, files)
    g.check_warmup(warm, ref)
    v.lab.reset(fresh)
    group.update(cold=True, references=[[g.corpus.revision(files), len(ref[0]["pages"])]])
    return [ref], (fresh, order[-1], proof["proof"])


def block(work, setup, trees, engines, group, entry, versions, refs, number, empty,
          *, arms=ARMS, start_arm=start, capture=None):
    sessions = {}
    times = group.setdefault("overhead", {})[str(number)] = {}
    phases = 1 if empty or not refs else 4
    with tempfile.TemporaryDirectory(dir=work) as tmp, ExitStack() as stack:
        def close(arm, runner):
            if hasattr(runner, "close"):
                before = clock()
                runner.close()
                times[arm]["close"] = clock()-before

        try:
            for i, order in enumerate(plan.schedule(group["index"], number, arms)[:phases]):
                rows = []
                for arm in order:
                    view = trees
                    if empty:
                        empty[0].mkdir()
                        view = delivery.cache.EmptyCache(trees, empty[0])
                    if arm not in sessions:
                        before = clock()
                        sessions[arm] = start_arm(arm, stack, setup, engines)
                        times[arm] = dict(open=clock()-before, close=0)
                    engine, runner = sessions[arm]
                    row = delivery.request(group, number, plan.PHASES[i], arm, Path(tmp), setup,
                                           view, entry, versions[i][1], refs[i] if refs else None,
                                           runner, (engine, engine))
                    rows.append(row)
                    group["rows"].append(row)
                    if capture:
                        capture(row, runner)
                    if empty:
                        close(arm, runner)
                        need(row["outcome"] == "ok" and row["final_read"] == empty[1] and
                             row["evidence"] == empty[2], "Different cold evidence")
                        v.lab.reset(empty[0])
                print(group["id"], number, plan.PHASES[i],
                      [(r["arm"], r["outcome"], round(r["ns"]/1e6)) for r in rows], flush=True)
                plan.verified(rows, failed=not refs)
                if not refs:
                    need(group["reference_failure"] == rows[0]["outcome"], "Changed diagnosis")
        finally:
            if not empty:
                for arm, (_, runner) in sessions.items():
                    close(arm, runner)


def run(args):
    directory, legacy, twins = (p.resolve() for p in (args.checkpoint, args.legacy, args.twins))
    before = build.verify(twins, directory)
    frames = args.frames.resolve()
    previous = build.old.verify(twins, frames)
    earlier = build.old.previous.verify(twins, legacy)
    need(not before["audit"] and not earlier["audit"] and not previous["audit"]
         and before["inputs"]["decoder"] and before["ledger"] == previous["ledger"] == earlier["ledger"]
         and before["inputs"]["reference"] == previous["inputs"]["reference"] == earlier["inputs"]["reference"],
         "Unmatched O2 engines")
    for arm in (legacy, frames, directory):
        listing = subprocess.check_output(["nm", "-S", arm/"checkpoint"])
        need(b" cp_macros\n" not in listing and b" nv_data\n" not in listing,
             "Unexpected audit symbol")
    out = build.native.destination(args.output)
    report = dict(engine=before, legacy=earlier, frames=previous, arch=platform.machine(), arms=list(ARMS),
                  groups=[], cold=args.cold, finished=False)

    def save():
        tmp = out/"pending.json"
        tmp.write_text(json.dumps(report, separators=(",", ":")))
        os.replace(tmp, out/"measurements.json")

    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            need(before["inputs"]["reference"] == g.sha(setup["stock"]), "Changed stock")
            report.update(trees=trees.indexes, format=setup["format"])
            erased = work/"erased"
            erased.mkdir()
            (erased/"checkpoint").symlink_to(directory/"erased")
            need(g.sha(erased/"checkpoint") == before["erased"], "Wrong compile-out executable")
            original = trees.arms["B"]
            need(not any(k.startswith("NOVATEX_") for k in original), "Inherited experiment")
            for index, (key, kind, entry, versions, _) in enumerate(corpus.versions(args)):
                if args.only and key not in args.only:
                    continue
                group = dict(id=key, index=index, group=kind, rows=[], completed=False,
                             edits=[s[0] for s in versions])
                report["groups"].append(group)
                empty = None
                try:
                    if args.cold:
                        refs, empty = empty_reference(work, setup, trees, entry, versions[0][1], group)
                    else:
                        refs = delivery.references(work, setup, trees, entry, versions, group)
                    for number in range(2 if refs else 1):
                        block(work, setup, trees, (legacy, frames, directory, erased),
                              group, entry, versions, refs, number, empty)
                        save()
                finally:
                    trees.arms["B"] = original
                group["completed"] = True
                save()
            need(not args.only or set(args.only) == {g["id"] for g in report["groups"]}, "Missing selection")
            need(before == build.verify(twins, directory) and earlier == build.old.previous.verify(twins, legacy)
                 and previous == build.old.verify(twins, frames),
                 "Binary drift")
        report.update(finished=True, isolated=True)
    finally:
        save()


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.description = __doc__
    for key in ("legacy", "checkpoint", "frames", "ams", "manuals", "guides"):
        parser.add_argument("--"+key, type=Path, required=True)
    parser.add_argument("--cold", action="store_true")
    parser.add_argument("--only", action="append")
    run(parser.parse_args())
