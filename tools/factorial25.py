#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Project-level factorial contrasts on two independent, reversed pairs."""
import argparse
from itertools import combinations, product
import json
from pathlib import Path
from statistics import mean, median

if __package__:
    from . import results25 as results
else:
    import results25 as results

need, stats = results.need, results.prior.old.stats.prior
FACTORS = "NUF"
CELLS = {("NL" if n else "ZL")+u*"U"+f*"F" if n+u+f else "ZL24": (n, u, f)
         for n, u, f in product((0, 1), repeat=3)}
TERMS = ["".join(keys) for n in (1, 2, 3) for keys in combinations(FACTORS, n)]
FIELDS = ("wall", "cpu", "first_pass", "reruns", "cpu_first", "cpu_reruns", "host", "load", "order")


def effect(values, term):
    """High minus low, twice differenced for pairs, three times for the triple."""
    need(values.keys() == CELLS.keys() and term in TERMS, "Incomplete contrast")
    total = 0
    for key, bits in CELLS.items():
        value = values[key]
        for factor, bit in zip(FACTORS, bits):
            if factor in term and not bit:
                value = -value
        total += value
    return total / (2**(3-len(term)))


def sessions(group, arms):
    frames = iter(zip(group["rounds"], group["usage"]))
    for block in group["blocks"]:
        rows = {}
        for name, (opening, closing) in zip(arms, block["costs"]):
            rows[name] = dict.fromkeys(FIELDS, 0)
            rows[name]["wall"] += (opening+closing)/1e6
        for step in block["steps"]:
            for pos, (name, _, ns, *_) in enumerate(step):
                (times, _, _), usage = next(frames)
                record = rows[name]
                record["wall"] += ns/1e6
                record["first_pass"] += times[0]/1e6
                record["reruns"] += sum(times[1:])/1e6
                record["cpu_first"] += usage[0][0]/1e3
                record["cpu_reruns"] += sum(v[0] for v in usage[1:])/1e3
                record["load"] += mean(v[1] for v in usage)/4000
                record["order"] += (pos+1)/4
        rows.pop("stock")
        for r in rows.values():
            r["host"] = r["wall"]-r["first_pass"]-r["reruns"]
            r["cpu"] = r["cpu_first"]+r["cpu_reruns"]
            need(r["host"] >= 0 and r["cpu"] > 0, "Clock accounting")
        yield rows
    need(next(frames, None) is None, "Unmatched rows")


def contrasts(rows):
    values = {name: {} for name in TERMS}
    for field in FIELDS:
        x = {k: v[field] for k, v in rows.items()}
        for term in TERMS:
            values[term][field] = effect(x, term)
        for a, b in (("NL", "NLUF"), ("NLU", "NLUF"), ("NLF", "NLUF"), ("NL", "NLU"),
                     ("NL", "NLF"), ("ZL24", "ZLUF"), ("ZLUF", "NLUF")):
            values.setdefault(b+"-"+a, {})[field] = x[b]-x[a]
    return values


def estimate(values):
    return dict(mean=mean(values), median=median(values), ci=stats.interval(values),
                positive=sum(x > 0 for x in values))


def reduce_pairs(data, repeat):
    need(data["series"] == "factors" and repeat["series"] == "repeat" and
         data["arms"] == repeat["arms"] and data["builds"] == repeat["builds"] and
         [g["id"] for g in data["groups"]] == [g["id"] for g in repeat["groups"]], "Unpaired repetitions")
    projects = {}
    for first, second in zip(data["groups"], repeat["groups"]):
        need(first["raw"] != second["raw"] and first["index"]+1 == second["index"], "Repeated block")
        projects[first["id"]] = [contrasts(r) for g in (first, second) for r in sessions(g, data["arms"])]
    result = {}
    for term in next(iter(projects.values()))[0]:
        totals = result[term] = {}
        for field in FIELDS:
            values = [[block[term][field] for block in project] for project in projects.values()]
            averages = [mean(p) for p in values]
            totals[field] = (estimate(averages) if field in ("wall", "cpu") else {"mean": mean(averages)})
            totals[field]["blocks"] = [mean(b) for b in zip(*values)]
    return dict(terms=result, projects=projects)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("first", type=Path)
    p.add_argument("second", type=Path)
    p.add_argument("--trial", action="store_true")
    args = p.parse_args()
    report = reduce_pairs(results.read(args.first, "factors", trial=args.trial),
                          results.read(args.second, "repeat", trial=args.trial))
    print(json.dumps(report, separators=(",", ":")))
