#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compare complete validation policies and retain the costly invalidations."""
import argparse
from collections import Counter
import json
from math import ceil
from pathlib import Path
import re
from statistics import median

if __package__:
    from . import guard_cost as lab
else:
    import guard_cost as lab

need = lab.need


def pair(data, scale=1):
    values = sorted(x/scale for x in data)
    return [round(median(values), 3), round(values[ceil(.95*len(values))-1], 3)] if values else None


def fingerprint(s):
    return isinstance(s, str) and re.fullmatch("[0-9a-f]{64}", s)


def natural(n):
    return type(n) is int and n >= 0


def observer_work(counts, *, legacy=False, window=None):
    """Lower bound on guard time, excluding selection and process disposal."""
    fields = lab.dependencies.metrics().keys()
    need(isinstance(counts, dict) and all(map(natural, counts.values())), "Invalid observer data")
    if window is not None and "window_bytes" in counts:
        # Window.compare records entire files, not buffer-sized multiples.
        fields = fields | {"window_bytes"}
        need(window <= counts["window_bytes"] <= counts.get("compared_bytes", 0), "Window accounting")
    need((counts.keys() == fields or legacy and counts.keys() == fields-{"idle_probes"})
         and counts["retained_bytes"] <= lab.dependencies.LIMIT, "Invalid observer fields or memory")
    # Only external checks compare prior contents. Hashing can also happen
    # during initial binding. Drains overlap preflight, binding or checks,
    # but never file reads. Directory scans are outside all of these.
    outer = counts["bind_ns"] + counts["external_ns"]
    reads = counts["hash_ns"] + counts["compare_ns"]
    need(counts["compare_ns"] <= counts["external_ns"] and reads <= outer and
         (not counts["compared_bytes"] or counts["compare_ns"]) and
         (not counts["hashed_bytes"] or counts["hash_ns"]), "Invalid observer read clocks")
    return max(outer + counts["preflight_ns"], reads + counts["events_ns"]) + counts["directory_ns"]


def check_guard(item, name, strict):
    idle, samples, rounds = item["idle"], item["guard"], item["passes_detail"]
    need(isinstance(idle, dict) and idle.keys() == {"Rss", "Pss", "Private_Dirty"} and
         all(map(natural, idle.values())) and idle["Private_Dirty"] <= idle["Pss"] <= idle["Rss"],
         "Invalid idle memory")
    need(isinstance(samples, list) and len(samples) == len(rounds) and
         all(isinstance(s, list) and len(s) == 5 and natural(s[0]) for s in samples) and
         item["guard_ns"] == sum(s[0] for s in samples), "Lost guard sample")
    budget = 0
    for (duration, path, why), (elapsed, counts, z, startup, _) in zip(rounds, samples):
        need(elapsed <= duration and z == startup and
             (z == "inherited" if path != "full" else z in ("fresh", "off")), "Invalid validation path")
        # A worker without a boundary closes outside the observation timer.
        limit = duration if why == "no-boundary" else elapsed
        if name == "ABZL":
            need(counts is None, "Unexpected observer data")
            budget += limit
            continue
        work = observer_work(counts, legacy=strict)
        need(work <= elapsed and work + counts["reap_ns"] <= limit,
             "Observer work exceeds pass budget")
        budget += counts["reap_ns"]
    return budget


def summary(report, previous):
    need(report["complete"] and [p["id"] for p in report["cases"]] == list(lab.CASES), "Incomplete corpus")
    seen, answer = {}, {}
    fields = "bind preflight hash compare directory events external reap".split()
    for name in lab.ARMS:
        calls, guards, walls, sessions, idle, rss, reasons, reaping = [], [], [], [], [], [], Counter(), []
        for index, group in enumerate(report["cases"]):
            control = previous[group["id"]]
            audited = [r for r in control["audit"] if r[0] not in ("unchanged", "undo", "redo")]
            need(index == group["index"] and len(group["blocks"]) == 2 and
                 len(group["references"]) == 4, "Lost control")
            for block, data in enumerate(group["blocks"]):
                need(len(data["rows"]) == 4 and isinstance(data.get("session"), dict) and
                     data["session"].keys() == set(lab.ARMS)-{"stock"},
                     "Missing edit or session")
                t = 0
                if name != "stock":
                    session = data["session"][name]
                    need(isinstance(session, list) and len(session) == 3 and all(map(natural, session)),
                         "Invalid session cost")
                    start, end, reap = session
                    t += start+end
                    reap_budget = end
                for i, row in enumerate(data["rows"]):
                    arms = row["arms"]
                    order = lab.prior.plan.schedule(index, block, lab.ARMS)[i]
                    digest, visual, read, writes = row["receipt"]
                    ref = group["references"][i]
                    source = control["references"][i]
                    need(order == [s["arm"] for s in arms] and visual == group["references"][i][3] and
                         ref[:2] == source[:2] and visual == source[3] and natural(ref[2]) and ref[2] > 0 and
                         fingerprint(ref[4]) and
                         fingerprint(digest) and len(read) == 5 and all(map(fingerprint, read[:2])) and
                         all(type(n) is int and n >= 0 for n in read[2:]) and read[2] >= max(1, *read[3:]) and
                         writes == control["receipts"][i][3] and
                         seen.setdefault((index, i), row["receipt"]) == row["receipt"], "Unpaired receipt")
                    item = arms[order.index(name)]
                    rounds = item["passes_detail"]
                    need(isinstance(rounds, list) and rounds and len(rounds) == len(audited[i][5]) and
                         all(isinstance(p, list) and len(p) == 3 and natural(p[0]) and p[0] > 0 and
                             p[1] in ("initial", "body", "full") for p in rounds) and
                         all(natural(item[k]) for k in ("ns", "rss", "guard_ns", "publish_ns")) and
                         item["rss"] > 0 and item["publish_ns"] > 0 and
                         0 <= item["guard_ns"] <= sum(p[0] for p in rounds) <= item["ns"]-item["publish_ns"] and
                         item["bytes"] in ("identical", "xref-id-only"), "Unaccounted pass or wait")
                    t += item["ns"]
                    rss.append(item["rss"])
                    if name != "stock":
                        reap_budget += check_guard(item, name, group.get("strict", True))
                        idle.append(item["idle"]["Pss"])
                    else:
                        need(not item["guard_ns"] and "guard" not in item and "idle" not in item and
                             all(p[1:] == ["full", None] for p in rounds),
                             "Reference used a holder")
                    if i:
                        reasons[rounds[0][2] or rounds[0][1]] += 1
                        walls.append(item["ns"])
                        guards.append(item["guard_ns"])
                        if name == "ABZLD":
                            calls.append(item["guard"])
                if name != "stock":
                    # Includes earlier retirements already charged to the requests.
                    need(reap <= reap_budget, "Cumulative reaping exceeds session budget")
                    reaping.append(reap)
                sessions.append(t)
        stats = answer[name] = dict(edits=dict(reasons), wait_ms=pair(walls, 1e6), guard_ms=pair(guards, 1e6),
                                    session_ms=pair(sessions, 1e6), reap_ms=pair(reaping, 1e6),
                                    pss_kib=pair(idle), max_rss_kib=max(rss))
        if calls:
            stats["parts_ms"] = {field: pair([sum(p[1][field+"_ns"] for p in row) for row in calls], 1e6)
                                 for field in fields}
            stats["bytes"] = {field: pair([sum(p[1][field+"_bytes"] for p in row) for row in calls])
                              for field in ("hashed", "compared", "reused")}
            stats["max_host_copy"] = max(p[1]["retained_bytes"] for row in calls for p in row)
            stats["idle_probes"] = sum(p[1].get("idle_probes", 0) for row in calls for p in row)
    return answer


def validate(data):
    strict, final = data["strict"], data["final"]
    need(strict["engine"] == final["engine"] and all(p.get("strict", True) for p in strict["cases"])
         and all(not p["strict"] for p in final["cases"]), "Different policies or binaries")
    for old, current in zip(strict["cases"], final["cases"]):
        need([r[:2]+r[3:4] for r in old["references"]] == [r[:2]+r[3:4] for r in current["references"]],
             "Changed source or visual")
    origin = Path(__file__).resolve().parents[1]/"benchmarks/general/arena.json"
    previous = {g["id"]: g for g in json.loads(origin.read_text())["warm"]}
    return {k: summary(data[k], previous) for k in ("strict", "final")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("strict", "final", "output", "read"):
        parser.add_argument("--"+name, type=Path)
    args = parser.parse_args()
    if args.read:
        result = json.loads(args.read.read_text())
    else:
        result = {key: json.loads((getattr(args, key)/"cost.json").read_text()) for key in ("strict", "final")}
    print(json.dumps(validate(result), indent=2))
    if args.output:
        args.output.write_text(json.dumps(result, separators=(",", ":"))+"\n")
