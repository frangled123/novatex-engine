#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Check balanced delivery blocks, then aggregate eligible pairs by manuscript."""

import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median

if __package__:
    from . import v2_results as plan
else:
    import v2_results as plan


def require(ok, message):
    if not ok:
        raise ValueError(message)


def eligible(project, row):
    """An external path must have passed the separate instrumented delivery too."""
    if row["arm"] not in plan.EXTERNAL:
        return True
    prior = [r for r in project["rows"] if r["arm"] == row["arm"] and
             r["block"] == "observe" and r["phase"] == row["phase"]]
    return len(prior) == 1 and prior[0]["outcome"] == "ok" and prior[0]["passes"] == row["passes"]


def controls(data, ordinary):
    """Empty-cache pairs and a single project with a real external backend."""
    require(data["finished"] and data["build"] == ordinary, "Changed control build")
    cold = []
    require(len(data["cold"]) == len({p["id"] for p in data["cold"]}) == 4, "Missing cold control")
    for p in data["cold"]:
        rows = p["rows"]
        require([r["block"] for r in rows] == [0, 0, 1, 1] and
                {r["arm"] for r in rows[:2]} == {"stock", "ABCD"} and
                [r["arm"] for r in rows] == [r["arm"] for r in reversed(rows)], "Wrong cold order")
        for row in rows:
            require(row["key"] == p["id"] and row["outcome"] == "ok" and
                    row["proof"] == p["reference"]["proof"] and row["ns"] > 0 and
                    row["bytes"] in ("identical", "xref-id-only"), "Changed cold evidence")
            cold.append(row)
    books = data["bibtex"]
    require([(b["block"], b["arm"]) for b in books] ==
            [(block, arm) for block in (0, 1) for arm in (plan.NATIVE if not block else plan.NATIVE[::-1])],
            "Wrong bibliography order")
    samples, seen = {}, {}
    for b in books:
        require([r["phase"] for r in b["rows"]] == list(plan.PHASES), "Missing bibliography revision")
        total = b["setup_ns"] + b["close_ns"]
        require(total > 0, "Missing session costs")
        for row in b["rows"]:
            phase, arm = row["phase"], b["arm"]
            signature = row["commands"], row["proof"], row["revision"]
            require(row["arm"] == arm and row["block"] == b["block"] and row["ns"] > 0 and
                    row["commands"] == plan.BIBTEX[phase] and
                    seen.setdefault(phase, signature) == signature, "Unverified bibliography")
            samples.setdefault(arm, {}).setdefault(phase, []).append((row["ns"]+total/len(plan.PHASES))/1e6)
    require(seen["first"][2] == seen["unchanged"][2] != seen["edit"][2] and
            seen["first"][1] == seen["unchanged"][1] != seen["edit"][1], "Missing bibliography edit")
    return dict(cold=plan.compare(cold, "ABCD"), bibtex_ms={
        arm: [round(median(t[p]), 4) for p in plan.PHASES] for arm, t in samples.items()})


def analyze(data, partial=False):
    groups = data["groups"]
    require(not data["ordinary"]["audit"] and data["audit"]["audit"] and
            data["ordinary"]["inputs"] == data["audit"]["inputs"], "Different sources or probes")
    require(len(groups) == len({g["id"] for g in groups}) and
            (partial or data["finished"] and len(groups) == 15), "Missing or repeated project")
    counts = Counter()
    phases = {}
    warnings = []
    paths = {}
    table = {}
    outcomes = {}
    for p in groups:
        if not p["finished"]:
            require(partial, "Incomplete group")
            continue
        key = p["id"]
        if not partial:
            require(p["index"] == len(outcomes), "Out of sequence")
        observations = p.get("paths", {})
        for phase, jobs in observations.items():
            require(jobs, "Empty audit")
            rec = paths.setdefault(phase, Counter())
            rec["projects"] += 1
            for j in jobs:
                c, d = j["C"], j["D"]
                require(c[2]+c[3]+d[8] == d[10] and j["A"][0] and j["reset"] == [0],
                        "Missing actual path")
                rec.update(jobs=1, b=j["B"][0], calls=d[10], c=c[2], original=c[3],
                           parameters=c[4], served=c[7], linked=c[11], names=c[8],
                           name_misses=c[9], invalid_definition=d[5], invalid_data=d[6],
                           d=d[8], d_empty=d[4], dynamic=d[9])
                rec["context_peak"] = max(rec["context_peak"], j["A"][0])
        if "reference_failure" in p:
            require([r["arm"] for r in p["rows"]] == plan.schedule(p["index"], 0)[0] and
                    all(r["phase"] == "first" and r["block"] == 0 for r in p["rows"]),
                    "Unreported failure")
            warnings.append([key, "reference", p["reference_failure"]])
        else:
            require(set(observations) == set(plan.PHASES), "Audit gap")
            require(len(p["references"]) == 2 and p["references"][0][0] != p["references"][1][0],
                    "Missing actual edit")
            for block in (0, 1):
                fresh = [r["arm"] for r in p["rows"] if r["block"] == block and
                         r["phase"] == "fresh-edit"]
                require(fresh == (["ABCD", "stock"] if (block+p["index"]) % 2 else ["stock", "ABCD"]),
                        "Incomplete fresh edit")
                for phase, arms in zip(plan.PHASES, plan.schedule(p["index"], block)):
                    seen = [r["arm"] for r in p["rows"] if r["block"] == block and r["phase"] == phase]
                    # If an external path fails it cannot contribute subsequent timings.
                    expected = [a for a in arms if not any(
                        r["arm"] == a and r["block"] == block and r["phase"] in plan.PHASES and
                        plan.PHASES.index(r["phase"]) < plan.PHASES.index(phase) and
                        r["outcome"] != "ok" for r in p["rows"])]
                    require(seen == expected, f"Wrong order for {key} {phase} {block}")
        matched = {}
        for r in p["rows"]:
            phase, arm, block = r["phase"], r["arm"], r["block"]
            require(r["key"] == key and r["ns"] > 0 and arm in plan.ARMS and
                    phase in (*plan.PHASES, "fresh-edit") and block in ("observe", 0, 1),
                    "Bad measurement")
            if r["outcome"] != "ok":
                warnings.append([key, phase, arm, block, r["outcome"], r.get("differences")])
            if block == "observe":
                if arm == "snap" and r["outcome"] == "ok":
                    counts["snap-"+phase+"-"+r["decision"]] += 1
                continue
            counts["all"] += 1
            counts[r["outcome"]] += 1
            if "reference_failure" in p:
                continue
            revision = p["references"][int(phase in ("edit", "fresh-edit"))][0]
            require(r["revision"] == revision, "Different revision")
            value = r.copy()
            if r["outcome"] == "ok":
                require(not r["differences"] and r["bytes"] in ("identical", "xref-id-only") and
                        r["rss"] > 0 and r["state"] >= 0 and (
                            r["passes"] > 0 or phase == "unchanged" and arm in plan.EXTERNAL),
                        "Unproven successful delivery")
                if arm in plan.NATIVE:
                    signature = (r["evidence"], r["pages"], r["passes"])
                    require(matched.setdefault(phase, signature) == signature,
                            f"Different per-pass evidence for {key} {phase}")
                if not eligible(p, r):
                    value["outcome"] = "unconfirmed"
                    warnings.append([key, phase, arm, block, "unconfirmed"])
                if phase in plan.PHASES:
                    # Charged over all three user requests, including the first one.
                    if arm != "stock":
                        value["ns"] += p["close"][str(block)][arm] / len(plan.PHASES)
            phases.setdefault(phase, []).append(value)
            if value["outcome"] == "ok":
                table.setdefault(key, {}).setdefault(phase, {}).setdefault(arm, []).append(
                    [round(value["ns"]/1e6, 3), r["passes"], r["rss"], r["state"]])
        outcomes[key] = p.get("reference_failure", "checked")
    summaries = {}
    for phase, rows in phases.items():
        summaries[phase] = {}
        for arm in plan.ARMS[1:]:
            samples = [r for r in rows if r["arm"] == arm]
            if not samples:
                continue
            keys = {r["key"] for r in samples if r["outcome"] == "ok"}
            valid = {k for k in keys if all(
                any(r["key"] == k and r["block"] == n and r["arm"] == a and r["outcome"] == "ok"
                    for r in rows) for n in (0, 1) for a in ("stock", arm))}
            pairs = [r for r in rows if r["key"] in valid]
            summaries[phase][arm] = plan.compare(pairs, arm)
            if arm != "ABCD" and arm in plan.NATIVE:
                valid_full = {k for k in valid if all(any(
                    r["key"] == k and r["arm"] == "ABCD" and r["outcome"] == "ok" and r["block"] == n
                    for r in pairs) for n in (0, 1))}
                summaries[phase][arm+"-to-full"] = plan.compare(
                    [r for r in pairs if r["key"] in valid_full], "ABCD", baseline=arm)
    result = dict(outcomes=outcomes, counters=counts, warnings=warnings, summaries=summaries,
                  observations=paths, projects=table)
    if "controls" in data:
        result["controls"] = controls(data["controls"], data["ordinary"])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--partial", action="store_true")
    parser.add_argument("--controls", type=Path)
    args = parser.parse_args()
    data = json.loads(args.file.read_text(encoding="utf-8"))
    if "columns" in data:
        if __package__:
            from .v2_fixture import expand
        else:
            from v2_fixture import expand
        data = expand(data)
    if args.controls:
        data["controls"] = json.loads(args.controls.read_text(encoding="utf-8"))
    print(json.dumps(analyze(data, args.partial), ensure_ascii=False))
