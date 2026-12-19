#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Bind serial shards to the registered workload, then reduce paired observations."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

if __package__:
    from . import study25 as study
else:
    import study25 as study

prior, need = study.check, study.check.need
FROZEN = {
    "baseline": "4dbbd798c3be537ec47d580655ee8ec0b5b93a8c61560589d004c2a7ed81b39a",
    "empty": "bcf07ff57271a2b7a96f4569fa6781a902ee0bc76768f8ae7c81b95f2f4f2c13",
    "factors": "66d65881c9613b5fc7a0fec06e2641a16ca247046e002ab067bd47929d3ec6ee",
    "repeat": "b1c3430d5c4985f1a4b5cbaa943c5844b957c14cd201f0fd529f9aea8f9d5103",
}


def usage(group):
    need(len(group["usage"]) == len(group["rounds"]), "Detached CPU clocks")
    for stats, (times, launches, _) in zip(group["usage"], group["rounds"]):
        need(len(stats) == len(times) == len(launches), "Missing process usage")
        for (cpu, load), ns in zip(stats, times):
            # wait4 reports CPU in microseconds. Allow rounding and kernel
            # accounting at a scheduler tick boundary, not a second process.
            need(prior.proof.natural(load) and prior.proof.natural(cpu) and 0 < cpu*1000 <= ns+20_000_000,
                 "Invalid CPU or load")


def identity(series, plan):
    keys = prior.frozen_record()
    return dict(study.header(series, plan, keys["builds"]),
                **{k: keys[k] for k in ("format", "trees", "host")})


def export(folder, series, plan, cases):
    info = identity(series, plan)
    keys = plan[study.SETS[series]]
    need(sorted(p.stem for p in folder.glob("*.json")) == sorted(keys), "Missing or extra shards")
    packed = []
    for key in keys:
        report = prior.read(folder/(key+".json"))
        need(all(report[k] == v for k, v in info.items()), "Different shard identity")
        group, = report["groups"]
        need(group["id"] == key, "Renamed subject")
        row, = prior.pack(report, cases, info["arms"], info["arms"])
        row.pop("audit", None)
        row["usage"] = [s["usage"] for s in group["rows"]]
        row["raw"] = prior.proof.digest(report)
        usage(row)
        packed.append(row)
    return dict(info, groups=packed)


def validate(data, series, plan, cases):
    info = identity(series, plan)
    need({k: v for k, v in data.items() if k != "groups"} == info, "Mixed runs or engines")
    keys = plan[study.SETS[series]]
    need([g["id"] for g in data["groups"]] == keys, "Lost or reordered pairs")
    need(len({g["raw"] for g in data["groups"]}) == len(keys), "Duplicate source report")
    for row in data["groups"]:
        need("audit" not in row and prior.proof.sha(row["raw"]), "Unknown provenance")
        group = row if info["cold"] else dict(row, audit=cases[row["id"]]["audit"])
        prior.validate_timing(group, cases, info["arms"], info["cold"], info["repeat"])
        usage(row)


def read(path, series, *, trial=False):
    plan, cases = study.inputs()
    if not trial:
        digest = sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        need(FROZEN.get(series) == digest, "No matching frozen record")
    data = prior.read(path)
    validate(data, series, plan, cases)
    return data


def pairs(data):
    """All walls in ns, including opening and closing once per session."""
    result = {}
    for g in data["groups"]:
        wall = result[g["id"]] = {}
        for index, arm in enumerate(data["arms"]):
            wall[arm] = [sum(b["costs"][index]) + sum(r[2] for phase in b["steps"] for r in phase
                                                     if r[0] == arm) for b in g["blocks"]]
    return result


def summary(data, plan):
    groups, arms = data["groups"], data["arms"]
    cold = data["cold"]
    totals = dict(projects=len(groups), deliveries=sum(len(g["rounds"]) for g in groups),
                  processes=sum(len(r[0]) for g in groups for r in g["rounds"]),
                  identical=sum(r[1] == "=" for g in groups for b in g["blocks"]
                                for phase in b["steps"] for r in phase))
    sets = dict(all=groups)
    if data["series"] == "baseline":
        sets.update({k: [g for g in groups if g["id"] in plan[k]] for k in ("replication", "tail")})
    report = dict(totals=totals, paired_ns=pairs(data))
    for label, subset in sets.items():
        phases = {"first": [0]} if cold else prior.old.PHASES
        if label == "tail":
            phases = {"tail": [1]}
        comparisons = report[label] = {}
        for key, selected in phases.items():
            stats = comparisons[key] = prior.contrasts(subset, arms, selected, "stock", cold)
            for a, b in (("ZL24", "NL"), ("NL", "NLUF")):
                stats[b+"-"+a] = prior.contrasts(subset, arms, selected, a, cold)[b]
    return report


def save(path, data):
    need(not path.exists(), "Existing record")
    def line(item):
        return json.dumps(item, separators=(",", ":"))
    head = line({k: v for k, v in data.items() if k != "groups"})
    path.write_text(head[:-1]+',"groups":[\n'+',\n'.join(map(line, data["groups"]))+'\n]}\n')


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("series", choices=study.SETS)
    p.add_argument("path", type=Path)
    p.add_argument("--trial", action="store_true")
    p.add_argument("--from-shards", type=Path)
    args = p.parse_args()
    plan, cases = study.inputs()
    if args.from_shards:
        need(args.trial, "Fresh samples require --trial")
        data = export(args.from_shards, args.series, plan, cases)
        validate(data, args.series, plan, cases)
        save(args.path, data)
    data = read(args.path, args.series, trial=args.trial)
    print(json.dumps(summary(data, plan), separators=(",", ":")))
