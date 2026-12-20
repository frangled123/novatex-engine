#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Serial, paired O2 full-process deliveries on the frozen revision histories."""
import json
import os
from pathlib import Path
import platform

if __package__:
    from . import measure24 as m, results24 as check
else:
    import measure24 as m
    import results24 as check

need, source = m.need, m.corpus24.prior
PLAN = "3a07a31028d4da1c793fda29a6ecaec320ea83e6d5a5db9cecd1a51f3a423d65"
SETS = {"baseline": "qualified", "factors": "factorial", "repeat": "factorial", "empty": "empty"}


def inputs():
    plan = source.read(source.DATA/"plan25.json", PLAN)
    prior = source.read(source.DATA/"delivery24.json", plan["history"])
    check.check_inventory(prior, True)
    check.check_history(prior)
    return plan, prior["cases"]


def flags(arm):
    if arm in m.FLAGS:
        return m.FLAGS[arm].copy()
    need(arm in ("ZLUF", "NLU", "NLF"), "Unregistered mode")
    options = m.FLAGS["NL" if arm.startswith("N") else "ZL24"].copy()
    if "U" in arm:
        options["NOVATEX_UNICODE"] = "1"
    if "F" in arm:
        options["NOVATEX_FUSED"] = "1"
    return options


class Process(m.Full):
    def __init__(self, arm):
        self.flags, self.history = flags(arm), []

    def __call__(self, *args):
        load = round(1000*os.getloadavg()[0])
        sample, raw, end = super().__call__(*args)
        self.history[-1]["usage"] = [sample["cpu_us"], load]
        return sample, raw, end


def start(arm, stack, setup, engines):
    return engines[int(arm != "ZL")], Process(arm)


def capture(row, runner):
    m.capture(row, runner)
    if row["outcome"] == "ok":
        row["usage"] = [s["usage"] for s in runner.history[-row["passes"]:]]


def save(path, data):
    pending = path.with_suffix(".pending")
    pending.write_text(json.dumps(data, separators=(",", ":"))+"\n")
    os.replace(pending, path)


def header(series, plan, builds):
    arms = plan["factors" if series in ("factors", "repeat") else "baseline"]
    return dict(plan=PLAN, series=series, arms=arms, switches={a: flags(a) for a in arms},
                builds=builds, repeat=series == "repeat", cold=series == "empty",
                host=[platform.system(), platform.machine(), platform.release()])


def measure(work, setup, trees, engines, project, info, path, start_arm=start, record=capture):
    index, (key, kind, entry, versions, _) = project
    group = dict(id=key, index=index+int(info["repeat"]), group=kind, rows=[], completed=False,
                 edits=[s[0] for s in versions])
    report = dict(info, groups=[group], complete=False)
    original = trees.arms["B"]
    try:
        empty = None
        if info["cold"]:
            refs, empty = m.prior.empty_reference(work, setup, trees, entry, versions[0][1], group)
        else:
            refs = m.prior.delivery.references(work, setup, trees, entry, versions, group)
        need(refs, "Previously qualified stock now rejected")
        for block in range(2):
            m.prior.block(work, dict(setup, exact=True, receipts=True), trees, engines, group, entry,
                          versions, refs, block, empty, arms=info["arms"], start_arm=start_arm, capture=record)
            save(path, report)
        group["completed"] = report["complete"] = True
    finally:
        trees.arms["B"] = original
        save(path, report)
    return report


def run(args):
    plan, cases = inputs()
    twins = args.twins.resolve()
    engines = args.previous.resolve(), args.checkpoint.resolve()
    info = header(args.series, plan, m.identities(twins, engines))
    need(info["builds"] == check.frozen_record()["builds"], "Foreign binaries")
    out = args.output.resolve()
    out.mkdir(exist_ok=args.resume)
    keys = plan[SETS[args.series]]
    projects = {p[0]: (i, p) for i, p in enumerate(m.corpus24.versions(args))}
    need(list(projects) == list(cases), "Changed population")
    with m.v.lab.lab(args, out) as (work, setup, trees):
        need(m.build.native.sha(setup["stock"]) == info["builds"]["stock"], "Wrong reference")
        info.update(format=setup["format"], trees=list(trees.indexes))
        for k in ("format", "trees", "host"):
            need(info[k] == check.frozen_record()[k], "Changed "+k)
        for key in keys:
            path = out/(key+".json")
            if path.exists():
                report = check.read(path)
                need(args.resume and report["groups"][0]["id"] == key and
                     all(report[k] == v for k, v in info.items()), "Different or incomplete shard")
            else:
                report = measure(work, setup, trees, engines, projects[key], info, path)
            check.pack(report, cases, info["arms"], info["arms"])
        need(m.identities(twins, engines) == info["builds"], "Changed binaries")


def arguments():
    p = m.v.lab.arguments()
    for name in ("previous", "checkpoint", "ams", "manuals", "guides", "pictures"):
        p.add_argument("--"+name, type=Path, required=True)
    p.add_argument("--resume", action="store_true")
    return p


if __name__ == "__main__":
    parser = arguments()
    parser.add_argument("--series", choices=SETS, required=True)
    run(parser.parse_args())
