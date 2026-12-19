#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Counterbalanced O2 deliveries. No subprocess inherits a holder implicitly."""
import json
import os
import platform
from pathlib import Path

if __package__:
    from . import adaptive24, build_native24 as build, arena_benchmark as prior, corpus24
else:
    import adaptive24
    import build_native24 as build
    import arena_benchmark as prior
    import corpus24

v, need = build.boot.v, build.need
BASE = {"NOVATEX_BOOT": "1", "NOVATEX_INFLATE": "1"}
FLAGS = {
    "stock": {}, "off": {}, "ZL": BASE, "ZL24": BASE,
    "NL": dict(NOVATEX_BOOT="1", NOVATEX_LAYOUT="1"),
    "ZLU": dict(BASE, NOVATEX_UNICODE="1"),
    "ZLF": dict(BASE, NOVATEX_FUSED="1"),
    "NLUF": dict(adaptive24.NATIVE, NOVATEX_BOOT="1"),
}
OLD = ("ABZ", "ABKZ", "ABZLD")
ARMS = (*FLAGS, *OLD, "ABfixed", "ABauto")
PROBES = (b"NVBOOT ", b"NVINFLATE ", b"NVFUSED ", b"NVLAYOUT ", b"NVUNICODE ", b"NVARENA ",
          b"NVSPAN ", b"NVBUFFERS ", b"NovaTeX layout fallback", b"NovaTeX startup fallback",
          b"NovaTeX format fallback", b"NovaTeX fused fallback", b"NovaTeX Unicode fallback")


class Full:
    def __init__(self, arm):
        self.flags = FLAGS[arm]
        self.history = []

    def __call__(self, command, folder, env, stem, files):
        need(not any(k.startswith("NOVATEX_") for k in env), "Ambient holder or mode")
        # No ledger, session, control socket, inherited fd or seed. This
        # call always performs Popen and wait4 on a new process.
        sample, raw, end = v.study.execute(command, folder, env | self.flags, stem, pass_fds=())
        need(not any(tag in raw for tag in PROBES) and not sample.get("resume"), "Invalid full execution")
        self.history.append(dict(path="exec", ns=sample["ns"], rss=sample["rss"]))
        return sample, raw, end


def start(arm, stack, setup, engines):
    old, new = engines
    if arm in FLAGS:
        return (old if arm == "ZL" else new), Full(arm)
    if arm in OLD:
        cls = adaptive24.dep.Efficient if arm == "ABZLD" else adaptive24.dep.verify_boot.verify.witness.Reviewed
        return old, stack.enter_context(cls(old, setup["stock"], bodies=arm == "ABKZ", inflate=True))
    need(arm in ("ABfixed", "ABauto"), "Unknown policy")
    return new, stack.enter_context(adaptive24.Adaptive(new, setup["stock"], adapt=arm == "ABauto"))


def capture(row, runner):
    if row["outcome"] != "ok":
        return
    history = runner.history[-row["passes"]:]
    need(len(history) == row["passes"], "Missing process")
    dispatch = row["dispatch"] = []
    for s, (ns, path, _) in zip(history, row["passes_detail"]):
        need(ns == s["ns"], "Detached timings")
        if isinstance(runner, Full):
            need(path == "full" and s["path"] == "exec", "Stateless process restored")
            dispatch.append(["exec", s["rss"]])
        else:
            need(bool(s.get("resume")) == (path != "full"), "Inconsistent resume")
            stats = s.get("validation", {})
            dispatch.append([s.get("layout", s["loader"]), s["rss"], s.get("startup", "off"), s.get("choice"),
                             s.get("cause"), s.get("retired"), s.get("stop"), s.get("select_ns"),
                             s.get("guard"), stats.get("preflight_ns"), stats.get("reap_ns"),
                             stats.get("retained_bytes", 0), s["candidate"], s["kernel"], s["loader"]])


def identities(twins, engines):
    a, b = build.boot.verify(twins, engines[0]), build.verify(twins, engines[1])
    old = json.loads((build.ROOT/"benchmarks/general/delivery23.json").read_text())["builds"]["engine"]
    need(not a["audit"] and not b["audit"] and a["erased"] == b["erased"] and
         a["binary"] == old["binary"] and a["inputs"] == old["inputs"], "Invalid O2 controls")
    return dict(stock=b["erased"], previous=a["binary"], current=b["binary"],
                ledger=b["ledger"], recipe=b["inputs"]["files"]["tools/build_native24.py"])


def run(args):
    twins = args.twins.resolve()
    engines = args.previous.resolve(), args.checkpoint.resolve()
    identity = identities(twins, engines)
    out = build.native.destination(args.output)
    record = dict(builds=identity, arms=ARMS, repeat=args.repeat, cold=args.cold, groups=[],
                  host=[platform.system(), platform.machine(), platform.release()], complete=False)

    def save():
        p = out/"progress.json"
        p.write_text(json.dumps(record, separators=(",", ":")))
        os.replace(p, out/"measurements.json")

    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            need(build.native.sha(setup["stock"]) == identity["stock"], "Wrong stock")
            record.update(format=setup["format"], trees=trees.indexes)
            original = trees.arms["B"]
            for index, (key, kind, entry, versions, _) in enumerate(corpus24.versions(args)):
                if key not in args.only:
                    continue
                group = dict(id=key, index=index+int(args.repeat), group=kind, rows=[], completed=False,
                             edits=[s[0] for s in versions])
                record["groups"].append(group)
                try:
                    empty = None
                    if args.cold:
                        refs, empty = prior.empty_reference(work, setup, trees, entry, versions[0][1], group)
                    else:
                        refs = prior.delivery.references(work, setup, trees, entry, versions, group)
                    need(refs, "Select only stock-qualified timings")
                    for number in range(2):
                        prior.block(work, dict(setup, exact=True, receipts=True), trees, engines, group, entry,
                                    versions, refs, number, empty, arms=ARMS, start_arm=start, capture=capture)
                        save()
                finally:
                    trees.arms["B"] = original
                group["completed"] = True
                save()
            need(set(args.only) == {g["id"] for g in record["groups"]}, "Lost timing subject")
            need(identities(twins, engines) == identity, "Changed binaries")
        record["complete"] = True
    finally:
        save()


if __name__ == "__main__":
    p = v.lab.arguments()
    for name in ("previous", "checkpoint", "ams", "manuals", "guides", "pictures"):
        p.add_argument("--"+name, type=Path, required=True)
    p.add_argument("--only", action="append", required=True)
    p.add_argument("--repeat", action="store_true")
    p.add_argument("--cold", action="store_true")
    run(p.parse_args())
