#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Recompute the LPeg gate without TeX. Sampling and elapsed time stay separate."""

import argparse
import json
from pathlib import Path
from statistics import mean, median

if __package__:
    from . import check_fmt_restore as prior, build_lpeg_span as build
else:
    import check_fmt_restore as prior
    import build_lpeg_span as build

need, corpus, tree = prior.need, prior.corpus, prior.tree
DATA = corpus.PLAN.with_name("lpeg-span.json")
CPU = ("span", "backtrack", "capture", "vm", "compile", "other_lpeg", "luaV_execute", "other")
PHASES = prior.PHASES
PLAN = [(p["id"], [s["sha256"] for s in p["steps"][:2]]) for p in corpus.register()["projects"]]
PLAN.append(("long", [prior.LONG]))


def totals(rows):
    return list(map(sum, zip(*rows)))


def span(row):
    sites, consumed, stops, *bins = row
    hits = sum(bins)
    need(stops <= hits and (sites or not hits) and
         sum(x*y for x, y in zip(bins, [0, 1, 8, 32, 256, 4096])) <= consumed and
         (bins[-1] or consumed <= sum(x*y for x, y in zip(bins, [0, 7, 31, 255, 4095]))),
         "Inconsistent spans")
    return dict(sites=sites, hits=hits, consumed=consumed, stops=stops, tested=consumed+stops, bins=bins)


def ratio(n, total):
    return 100*n/total if total else 0


def breakdown(count, samples):
    a, b = span(count[7:16]), span(count[16:])
    need(count[1] <= min(count[0], b["sites"]) and count[4] <= count[2], "Pattern accounting")
    return dict(events=count[:7], ordinary=a, eligible=b,
                percent={k: ratio(b[k], a[k]+b[k]) for k in ("sites", "hits", "tested")},
                cpu_ns=samples[0], pc=dict(zip(CPU, samples[1:])),
                scan_percent=ratio(samples[1], sum(samples[1:])))


def qualifies(groups):
    for phase in ("first", "edit"):
        values = list(groups[phase].values())
        if (2*sum(v["eligible"]["hits"] > 0 for v in values) < len(values)
                or max(median(v["percent"][k] for v in values) for k in ("hits", "tested")) < 1
                or mean(v["scan_percent"] for v in values) < .5):
            return False
    return True


def census(data):
    hashes = json.loads(DATA.with_name("lua-startup.json").read_text())["hashes"]
    stamp = data["build"]
    need(data["finished"] is True and data["plan"] == corpus.PIN and data["tree"] == tree.TREE
         and len(data["indexes"]) == 3 and all(map(prior.checksum, data["indexes"])), "Incomplete corpus")
    need(all(stamp[k] == hashes[k] for k in ("reference", "format"))
         and stamp["source"] == build.base.DIGESTS["lpeg"]
         and stamp["observer"] == build.native.sha(corpus.ROOT/build.OBSERVER)
         and all(map(prior.checksum, stamp.values()))
         and len({stamp[k] for k in ("reference", "count", "sample")}) == 3, "Wrong probes")
    need([(p["id"], p["revisions"]) for p in data["projects"]] == PLAN, "Registration changed")
    groups = {ph: {} for ph in PHASES}
    result = {}
    for p in data["projects"]:
        key = p["id"]
        if key == "xiaoshan":
            need(not p["refs"] and p["stop"][0] == "overfull-vbox-line-13" and
                 p["stop"][1] > 0 and p["stop"][2] == 2, "Lost reference failure")
            continue
        phases = PHASES[:2] if key == "long" else PHASES
        need(len(p["count"]) == len(phases) == len(p["sample"]) and
             len(p["refs"]) == len(p["revisions"]) and set(p["checks"]) == set(phases) and
             all(map(prior.checksum, p["checks"].values())), "Incomplete trace")
        for phase, counts, samples in zip(phases, p["count"], p["sample"]):
            need(1 < len(counts) == len(samples) <= 6, "Mismatched passes")
            for row, length in ((counts, 25), (samples, 9)):
                need(row[0] in ("identical", "xref-id-only") and
                     all(len(r) == length and all(type(i) is int and i >= 0 for i in r) for r in row[1:]),
                     "Different output or invalid counter")
            for c, s in zip(counts[1:], samples[1:]):
                need(s[0] and sum(s[1:]), "Missing CPU evidence")
                breakdown(c, s)
            item = breakdown(totals(counts[1:]), totals(samples[1:]))
            if key == "long":
                result["long_"+phase] = item
            else:
                groups[phase][key] = item
    for phase, group in groups.items():
        projects = [p for p in data["projects"] if p["id"] in group]
        counts, samples = (totals([r for p in projects for r in p[k][PHASES.index(phase)][1:]])
                           for k in ("count", "sample"))
        result[phase] = dict(total=breakdown(counts, samples), projects=group,
                             mean_span_cpu=mean(x["scan_percent"] for x in group.values()),
                             median_pct={k: median(x["percent"][k] for x in group.values())
                                         for k in ("hits", "tested")})
    result["eligible"] = qualifies(groups)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    args = parser.parse_args()
    print(json.dumps(census(json.loads(args.data.read_text())), indent=2))


if __name__ == "__main__":
    main()
