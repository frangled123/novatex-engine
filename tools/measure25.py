#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Final ordinary engines, matched cold, replicated, adaptive and held-out sessions."""
from pathlib import Path
import platform

if __package__:
    from . import verify25 as audit, study25 as study
else:
    import verify25 as audit
    import study25 as study

m, need = study.m, study.need
BULK = m.FLAGS["NL"] | audit.policy.bulk.BULK
DIRECT = {"stock": {}, "off25": {}, "NL": m.FLAGS["NL"], "NL25": m.FLAGS["NL"], "bulk": BULK}
POLICY = ("ABfixed25", "ABauto25")
LEGACY = (*m.OLD, "ABfixed", "ABauto")
ARMS = (*DIRECT, *LEGACY, *POLICY)
SETS = {
    "main": ("logbook", "routes", "bulletin", "tide", "field", "test-microtype", "lua-tinyyaml",
             "active", "node-callback", "literature", "calligraphy", "test1"),
    "repeat": ("logbook", "routes", "tide", "test1"),
    "held": ("ltnews34", "ltnews38", "ltnews39", "l3news12"),
    "empty": ("tide", "caption"),
}
TAIL = ("logbook", "field", "test-microtype", "test1")


class Fresh(study.Process):
    def __init__(self, arm):
        self.flags, self.history = DIRECT[arm].copy(), []

    def __call__(self, *args):
        sample, raw, end = super().__call__(*args)
        need(b"NVBULK " not in raw and b"NovaTeX bulk fallback" not in raw, "Reader changed")
        return sample, raw, end


def start(arm, stack, setup, engines):
    if arm in DIRECT:
        return (engines[1] if arm == "NL" else engines[2]), Fresh(arm)
    if arm in LEGACY:
        return m.start(arm, stack, setup, engines[:2])
    need(arm in POLICY, "Unknown comparison")
    runner = audit.ENGINE(engines[2], setup["stock"], adapt=arm == "ABauto25")
    return engines[2], stack.enter_context(runner)


def capture(row, runner):
    if isinstance(runner, Fresh):
        study.capture(row, runner)
        return
    m.capture(row, runner)
    if row["outcome"] == "ok" and isinstance(runner, audit.ENGINE):
        for receipt, sample in zip(row["dispatch"], runner.history[-row["passes"]:]):
            receipt.append(sample["extension"])


def identities(twins, engines):
    controls = m.identities(twins, engines[:2])
    final = audit.build.verify(twins, engines[2])
    need(controls == study.check.frozen_record()["builds"] and not final["audit"] and
         final["erased"] == controls["stock"] and final["ledger"] == controls["ledger"],
         "Foreign ordinary binary or ledger")
    return dict(controls, bulk=final["binary"], bulk_recipe=final["inputs"]["files"]["tools/build_bulk25.py"])


def schedule(series):
    return list(ARMS if series == "main" else (*DIRECT, *POLICY))


def run(args):
    series = args.series
    twins = args.twins.resolve()
    engines = args.previous.resolve(), args.checkpoint.resolve(), args.bulk.resolve()
    ids = identities(twins, engines)
    out = args.output.resolve()
    out.mkdir(exist_ok=args.resume)
    items = {p[0]: (i, p) for i, p in enumerate(audit.versions(args))}
    need(len(items) == 78, "Missing cohort")
    info = dict(builds=ids, arms=schedule(series), series=series, cold=series == "empty", repeat=series == "repeat",
                host=[platform.system(), platform.machine(), platform.release()], plan=study.PLAN)
    with m.v.lab.lab(args, out) as (work, setup, trees):
        info.update(format=setup["format"], trees=list(trees.indexes))
        need(m.build.native.sha(setup["stock"]) == ids["stock"] and
             all(info[k] == study.check.frozen_record()[k] for k in ("format", "trees", "host")),
             "Changed timing environment")
        for key in SETS[series]:
            path = out/(key+".json")
            if path.exists():
                report = study.check.read(path)
                group, = report["groups"]
                need(args.resume and report["complete"] is True and group["id"] == key and group["completed"]
                     and all(report[k] == v for k, v in info.items()), "Different or incomplete report")
            else:
                study.measure(work, setup, trees, engines, items[key], info, path, start, capture)
        need(identities(twins, engines) == ids, "Changed controls")


if __name__ == "__main__":
    p = study.arguments()
    p.add_argument("--bulk", type=Path, required=True)
    p.add_argument("--series", choices=SETS, required=True)
    run(p.parse_args())
