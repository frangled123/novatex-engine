#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Recompute LPeg eligibility and paired wall times, independent of the local TeX build."""

import argparse
from collections import Counter
import json
from pathlib import Path
import random
from statistics import mean, median

if __package__:
    from . import bench_edits, check_fmt_restore as prior, build_lpeg_span as build
else:
    import bench_edits
    import check_fmt_restore as prior
    import build_lpeg_span as build

need, corpus, tree = prior.need, prior.corpus, prior.tree
DATA = corpus.PLAN.with_name("lpeg-span.json")
CPU = ("span", "backtrack", "capture", "vm", "compile", "other_lpeg", "luaV_execute", "other")
PHASES = prior.PHASES
PLAN = [(p["id"], [s["sha256"] for s in p["steps"][:2]]) for p in corpus.register()["projects"]]
PLAN.append(("long", [prior.LONG]))


def orders(index, reverse=False):
    arms = list(prior.SETTINGS)
    random.Random(170067+index).shuffle(arms)
    rows = [arms[i:]+arms[:i] for i in range(3)]
    return [row[::-1] for row in rows] if reverse else rows


def real_hits(data, traces):
    expected = data["projects"][0]["count"][0][1:]
    need(len(expected) == len(traces), "Missing audit")
    for counts, (total, fast, searches, seen) in zip(expected, traces):
        a, b = span(counts[7:16]), span(counts[16:])
        need(total == a["hits"]+b["hits"] and fast == b["hits"] > 0 and
             searches == fast-b["bins"][0] and 0 < seen <= b["sites"], "Missing real hits")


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


def check_refs(p):
    if p["id"] == "xiaoshan":
        reason, ns, passes = p["stop"]
        need(not p["refs"] and reason == "overfull-vbox-line-13" and type(ns) is int and ns > 0
             and passes == 2, "Lost reference failure")
        return
    need(len(p["refs"]) == len(p["revisions"]) and
         all(type(x) is int and x > 0 for row in p["refs"] for x in row)
         and all(len(row) == 3 and row[1] <= 5 for row in p["refs"])
         and (p["id"] != "long" or p["refs"][0][2] == 24), "Missing clean build")


def census(data):
    hashes = json.loads(DATA.with_name("lua-startup.json").read_text())["hashes"]
    stamp = data["build"]
    need(set(data) == {"finished", "plan", "tree", "indexes", "projects", "build"}
         and set(stamp) == {"reference", "format", "source", "observer", "text", "sample", "count"}
         and data["finished"] is True and data["plan"] == corpus.PIN and data["tree"] == tree.TREE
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
        check_refs(p)
        if key == "xiaoshan":
            need(set(p) == {"id", "revisions", "refs", "stop"}, "Unexpected exclusion")
            continue
        phases = PHASES[:2] if key == "long" else PHASES
        need(set(p) == {"id", "revisions", "refs", "checks", "sample", "count"} and
             len(p["count"]) == len(phases) == len(p["sample"]) and set(p["checks"]) == set(phases) and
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


def controls(observed, gate):
    stamp = gate["variant"]
    need(set(gate) == {"finished", "variant", "indexes", "script", "output", "branch", "real",
                       "costs", "semantics", "edits"} and gate["finished"] is True
         and gate["indexes"] == observed["indexes"]
         and set(stamp) == {"reference", "format", "patch", "builder", "candidate", "audit", "asan"}
         and len(set(stamp.values())) == len(stamp) and all(map(prior.checksum, stamp.values()))
         and all(stamp[k] == observed["build"][k] for k in ("reference", "format"))
         and stamp["patch"] == build.native.sha(corpus.ROOT/build.PATCH)
         and stamp["builder"] == build.native.sha(Path(build.__file__))
         and gate["script"] == build.native.sha(corpus.ROOT/"tests/lpeg_control.lua")
         and prior.checksum(gate["output"]), "Different experiment")
    branch = gate["branch"]
    n, fast, searches, seen = branch["on"]
    need(set(branch) == {"on", "off", "default", "unknown"} and n > fast > searches > 0 and seen == 256 and
         all(branch[k] == [n, 0, 0, 0] for k in ("default", "off", "unknown")),
         "Wrong branch or fallback")
    real_hits(observed, gate["real"])
    costs = gate["costs"]
    counts = [50000, *(min(300000, 33554432//(x+1)) for x in (0, 1, 4, 16, 64, 2048, 65536))]
    need([r[0] for r in costs] == [a for block in orders(0) for a in block] and all(
         [n for n, us in r[1:]] == counts and all(type(us) is int and us > 0 for n, us in r[1:])
         for r in costs), "Missing local control")
    need(set(gate["semantics"]) == {"macros", "callbacks", "writes", "error", "symbols", "table"}
         and all(map(prior.checksum, gate["semantics"].values())), "Lost effects")
    history = list(bench_edits.history())
    need(list(gate["edits"]) == [label for label, _, _ in history], "Edit order")
    for i, (label, files, _) in enumerate(history):
        revision, passes, pages, kind, proof = gate["edits"][label]
        need(revision == corpus.revision(files) and pages == (2 if i < 3 else 3) and
             passes == (2, 1, 1, 2, 1, 2, 1)[i] and kind in ("identical", "xref-id-only")
             and prior.checksum(proof),
             "Edit evidence")


def screen(runs):
    """Only the first three rotations of independent general manuscripts."""
    general = {k: v[:3] for k, v in runs.items() if k != "long"}
    need(general and all(len(v) == 3 for v in general.values()), "Incomplete screen")
    winners = set(general)
    detail = {}
    for i in (0, 2):
        phase = detail[PHASES[i]] = {}
        phase["noise"] = mean(prior.paired(v, "stock", "off", i)["abs_percent"]
                              for v in general.values())
        for control in ("stock", "off"):
            savings = {k: prior.paired(v, control, "on", i)["percent"] for k, v in general.items()}
            phase[control] = mean(savings.values())
            winners.intersection_update(k for k, value in savings.items() if value > 0)
    extra = 3*len(winners) >= 2*len(general) and all(
        min(p["stock"], p["off"]) > p["noise"] for p in detail.values())
    return dict(extend=extra, both=sorted(winners), phases=detail)


def decode_blocks(item):
    return [{arm: rows for arm, *rows in b} for b in item["blocks"]]


def validate(data):
    need(set(data) == {"census", "controls", "projects"}, "Unexpected public field")
    observed = data["census"]
    controls(observed, data["controls"])
    need([(p["id"], p["revisions"]) for p in data["projects"]] == PLAN, "Missing or wrong revisions")
    blocks = {}
    for i, p in enumerate(data["projects"]):
        key = p["id"]
        check_refs(p)
        fields = {"id", "revisions", "refs", "checks", "blocks"}
        if key == "xiaoshan":
            need(set(p) == fields | {"stop"} and not p["blocks"] and not p["checks"], "Lost stop")
            continue
        phases = PHASES[:2] if key == "long" else PHASES
        expected = observed["projects"][i]
        need(set(p["checks"]) == set(phases) and all(map(prior.checksum, p["checks"].values()))
             and [r[1:] for r in p["refs"]] == [r[1:] for r in expected["refs"]], "Different controls")
        schedule = orders(i)
        if "extra" in p:
            fields.add("extra")
            need(set(p["extra"]) == {"refs"} and [r[1:] for r in p["extra"]["refs"]] ==
                 [r[1:] for r in p["refs"]], "Different confirmation")
            check_refs(dict(p, refs=p["extra"]["refs"]))
            schedule += orders(i, True)
        need(set(p) == fields and [[a[0] for a in b] for b in p["blocks"]] == schedule,
             "Different rotation")
        blocks[key] = decode_blocks(p)
        for block in blocks[key]:
            for rows in block.values():
                need(len(rows) == len(phases), "Missing phase")
                for row, diagnostic in zip(rows, expected["count"]):
                    need(len(row) == 1+len(diagnostic) and all(
                        len(s) == 4 and type(s[3]) is int and s[3] > 0 for s in row[2:]), "Missing process")
                    prior.check_run([*row[:2], *(s[:3] for s in row[2:])])
    decision = screen(blocks)
    need(all(len(b) == (6 if decision["extend"] else 3) for b in blocks.values()), "Stop rule")
    return blocks, decision


def summarize(data):
    counts = census(data["census"])
    need(counts["eligible"], "Missing measured opportunity")
    blocks, decision = validate(data)
    costs = data["controls"]["costs"]
    local = {k: [median(1000*r[i][1]/r[i][0] for r in costs if r[0] == k) for i in range(1, 9)]
             for k in prior.SETTINGS}
    result = dict(census=counts, screen=decision, local_ns=local)
    result["deliveries"] = dict(Counter(row[1] for rows in blocks.values() for b in rows
                                        for seq in b.values() for row in seq))
    result["pages"] = sum((p["refs"][0][2]+sum(r[2] for r in p["refs"]))*3*len(p["blocks"])
                          for p in data["projects"] if p["blocks"])
    long = {"long": blocks.pop("long")}
    for group, runs in (("general", blocks), ("long", long)):
        results = result[group] = {}
        for i, phase in enumerate(PHASES[:2] if group == "long" else PHASES):
            arms = {k: prior.stats.arm_summary(runs, k, i) for k in prior.SETTINGS}
            for k, record in arms.items():
                record["cpu_ms"] = mean(median(sum(s[3] for s in r[k][i][2:]) for r in rows)
                                        for rows in runs.values())/1000
                record["max_rss_kib"] = max(s[1] for rows in runs.values()
                                             for r in rows for s in r[k][i][2:])
            pairs = {a+"-"+b: prior.stats.comparison(runs, a, b, i)
                     for a, b in (("stock", "on"), ("off", "on"), ("stock", "off"))}
            if group == "long":
                for pair in pairs.values():
                    del pair["ci"], pair["percent_ci"]
            projects = {key: {k: prior.paired(rows, *k.split("-"), i) for k in pairs}
                        for key, rows in runs.items()}
            results[phase] = dict(arms=arms, pairs=pairs, projects=projects)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--census", type=Path)
    group.add_argument("--export", type=Path, nargs=3, metavar=("CENSUS", "CONTROLS", "STUDY"))
    args = parser.parse_args()
    if args.census:
        print(json.dumps(census(json.loads(args.census.read_text())), indent=2))
        return
    if args.export:
        observed, gate, study = (json.loads(path.read_text()) for path in args.export)
        need(study["finished"] is True and all(study[k] == gate[k] for k in ("indexes", "variant")),
             "Did not time the tested candidate")
        data = dict(census=observed, controls=gate, projects=study["projects"])
    else:
        data = json.loads(args.data.read_text())
    print(json.dumps(summarize(data), indent=2))
    if args.export:
        need(args.data.resolve().is_relative_to(corpus.ROOT/"out"), "Export below out/")
        raw = json.dumps(data, separators=(",", ":")).replace('{"id":', '\n{"id":')
        for arm in prior.SETTINGS:
            raw = raw.replace('["'+arm+'",', '\n  ["'+arm+'",')
        with args.data.open("x") as stream:
            stream.write(raw+"\n")


if __name__ == "__main__":
    main()
