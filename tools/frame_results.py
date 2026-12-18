#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Portable paired frame deliveries. Retain native per-pass wall times."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median

if __package__:
    from . import delivery_results as base
else:
    import delivery_results as base

require = base.require
ARMS = ("stock", "off", "C", "AB", "ABC", "F", "FS", "FD", "FSD", "ABFSD")
STATELESS = ("stock", "off", "C", "F", "FS", "FD", "FSD")
OPTIONS = dict(arms=ARMS, stateless=STATELESS)
PRIOR_COUNT = 26  # frozen prefix of the delivery corpus, including its own supplements
COUNTERS = ("calls", "requests", "hits", "direct", "substitute", "scan_direct", "simple", "delivered",
            "main_direct", "groups", "shared", "template_hits")


def activity(item):
    """Keep the native counters attached to their specific audited pass.

    The checkpoint child inherits prefix counters. Never sum them as new work.
    """
    result = []
    for row in item["rows"]:
        if row["arm"] != "checkpoint":
            continue
        for sample in row.get("samples", []):
            ft = sample.get("frames")
            require(("spans" in sample) == bool(ft) and "runs" not in sample, "Detached kernel evidence")
            if ft:
                require([ft["hits"], ft["calls"]] == sample["spans"][:2], "Mismatched kernel counters")
            result.append([ft[k] for k in COUNTERS] if ft else None)
    return result


def check_activity(group):
    passes = [] if group["failed"] else [p for r in group["audit"] for p in r[5]]
    require(len(passes) == len(group["activity"]), "Missing audited pass")
    for values, p in zip(group["activity"], passes):
        path, _, _, _, _, execution, _ = p
        if values is None:
            require(not execution and path not in ("F", "I", "B", "no-aux", "no-boundary"),
                    "Unreported kernel")
            continue
        require(all(type(n) is int and n >= 0 for n in values), "Invalid counter")
        calls, requests, hits, direct, param, scan, simple, delivered, main, groups, _, templates = values
        require(min(calls, main, scan, groups, templates) > 0 and main <= delivered and
                requests >= hits >= direct >= param+scan+simple+delivered and
                ((path == "no-aux" and not execution) or
                 (len(execution) == 6 and calls == execution[0]+execution[3])),
                "Inconsistent kernel execution")


def export(reports, proofs):
    proof_build, identity = None, None
    checks, kinds, counters = {}, {}, {}
    for proof in proofs:
        require(proof["complete"] and proof["build"]["audit"] is True and
                not checks.keys() & proof["results"].keys(), "Incomplete or duplicate audit")
        proof_build = proof_build or proof["build"]
        require(proof["build"] == proof_build, "Different audit engines")
        for name, item in proof["results"].items():
            checks[name] = base.audit(item)
            kinds[name] = item["group"]
            counters[name] = activity(item)
    data = dict(fields=list(base.FIELDS), warm=[], cold=[], excluded=[],
                arms=list(ARMS), cold_arms=list(ARMS), counters=list(COUNTERS))
    for report in reports:
        require(report["finished"] and report["isolated"] and report["arms"] == list(ARMS),
                "Incomplete or mixed timing")
        meta = {k: report[k] for k in ("arch", "isolated", "format", "trees", "engine", "legacy")}
        identity = identity or meta
        require(identity == meta, "Changed binary or tree")
        for group in report["groups"]:
            require(kinds.get(group["id"]) == group["group"], "Mismatched project class")
            item = base.compact(group, checks[group["id"]], report["cold"], **OPTIONS)
            if not report["cold"]:
                item["activity"] = counters[group["id"]]
            item["rounds_ns"] = [[p[0] for p in r["passes_detail"]] for r in group["rows"]]
            data["cold" if report["cold"] else "warm"].append(item)
    require(identity and checks and checks.keys() == {g["id"] for g in data["warm"]}, "Lost proof")
    data["builds"] = dict(identity, audit=proof_build)
    for kind in ("warm", "cold"):
        data[kind].sort(key=lambda g: g["index"])
    validate(data)
    return data


def validate(data):
    base.validate(data, cold_arms=ARMS, **OPTIONS)
    require(data["warm"] and not data["excluded"] and data["counters"] == list(COUNTERS),
            "Unexpected sample selection or counters")
    for group in data["warm"]:
        check_activity(group)
    for group in data["warm"] + data["cold"]:
        for block in group["blocks"]:
            for arm, (_, stop) in zip(ARMS, block["costs"]):
                require(arm not in STATELESS or stop == 0, "Teardown on a stateless arm")
        rows = [row for block in group["blocks"] for step in block["steps"] for row in step]
        require(len(group["rounds_ns"]) == len(rows), "Missing pass times")
        for row, times in zip(rows, group["rounds_ns"]):
            arm, _, ns, passes, _, state, guard, repeat, publish, paths, _ = row
            require(all(type(t) is int and t > 0 for t in times) and
                    len(times) == len(paths) and repeat == sum(times[1:]), "Changed pass budget")
            if not group["failed"]:
                require(len(times) == passes and guard <= sum(times) <= ns-publish, "Impossible total")
                if arm in STATELESS:
                    require(not state and not guard and all(path == "F" for path in paths),
                            "Unowned state on full build")


def coverage(groups, arm):
    first = [r for g in groups for r in base.visits(g, arm, [0])]
    edits = [r for g in groups for r in base.visits(g, arm, [1, 2, 3])]
    rows = first+edits
    costs = [b["costs"][ARMS.index(arm)] for g in groups for b in g["blocks"]]
    def ms(values):
        return round(median(values)/1e6, 4)
    return dict(deliveries=Counter(r[1] for r in rows), initial=Counter(p for r in first for p in r[9]),
                edit_path=Counter(r[9][0] for r in edits), paths=Counter(p for r in rows for p in r[9]),
                open_ms=ms(c[0] for c in costs), close_ms=ms(c[1] for c in costs),
                publish_ms=ms(r[8] for r in rows), guard_ms=ms(r[6] for r in edits),
                repeat_ms=ms(r[7] for r in first), rss_kib=max(r[4] for r in rows),
                retained_bytes=max(r[5] for r in rows))


def cohorts(groups):
    # Two original manuscripts also use the "supplement" label.
    return dict(prior=[g for g in groups if g["index"] < PRIOR_COUNT],
                held=[g for g in groups if g["group"] == "manual"],
                supplement=[g for g in groups if g["index"] >= PRIOR_COUNT and g["group"] == "supplement"],
                tail=[g for g in groups if g["id"] in ("logbook", "long", "field")])


def summarize(data):
    validate(data)
    groups = [g for g in data["warm"] if not g["failed"]]
    require(groups, "No comparable manuscripts")
    result = dict(failed={g["id"]: g["failed"] for g in data["warm"] if g["failed"]},
                  coverage={a: coverage(groups, a) for a in ARMS})
    result["audit"] = dict(revisions=sum(len(g["audit"]) for g in groups),
                           compiled=sum(bool(a) for g in groups for a in g["activity"]),
                           paths=Counter(p[0] for g in groups for r in g["audit"] for p in r[5]))
    for name, phases in base.PHASES.items():
        result[name] = base.comparison(groups, ARMS, phases)
    result["cold"] = base.comparison(data["cold"], ARMS, [0], True)
    for arm in ("AB", "off"):
        result[arm] = {n: base.comparison(groups, ARMS, phases, baseline=arm)
                       for n, phases in base.PHASES.items() if n != "next"}
    for name, selected in cohorts(groups).items():
        result[name] = {n: base.comparison(selected, ARMS, phases)
                        for n, phases in base.PHASES.items() if n in ("first", "edit", "sustained", "session")}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--read", type=Path)
    inputs.add_argument("--measurements", nargs="+", type=Path)
    parser.add_argument("--proof", nargs="+", type=Path)
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    if args.read:
        data = base.load(args.read)
    else:
        require(args.proof, "Missing audit")
        data = export(map(base.load, args.measurements), map(base.load, args.proof))
    summary = summarize(data)
    if args.save:
        with args.save.open("x", encoding="utf-8", newline="\n") as f:
            base.save(data, f)
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
