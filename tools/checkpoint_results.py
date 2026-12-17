#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Reject broken pairs. Give each project one vote, even after undo/redo."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median

if __package__:
    from . import v2_results as prior
else:
    import v2_results as prior

EXTERNAL = ("plain", "snap")
ARMS = ("stock", "ABCD", "disabled", "bodies", "resume", "both", *EXTERNAL)
PHASES = ("first", "edit", "undo", "redo")


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def schedule(index, block):
    require(index >= 0 and block in (0, 1), "Unknown sequence")
    base = [0, 1, 7, 2, 6, 3, 5, 4]
    if block:
        base.reverse()
    return [[ARMS[(i+index+phase*3) % 8] for i in base] for phase in range(4)]


def validate(group):
    require(group["completed"], "Incomplete measurement")
    rows, key = group["rows"], group["id"]
    failed = "reference_failure" in group
    if not failed:
        refs = group["references"]
        require(len(refs) == 2 and refs[0][0] != refs[1][0], "No real edit")
    expected = []
    for block in range(1 if failed else 2):
        disabled = set()
        overhead = group["overhead"][str(block)]
        require(set(overhead) == set(ARMS) and all(cost["open"] >= 0 and
                cost.get("close", 0) >= 0 for cost in overhead.values()), "Invalid setup costs")
        require(all("close" in overhead[a] for a in ("ABCD", "both", "resume", *EXTERNAL)),
                "Missing disposal")
        for phase, order in zip(PHASES[:1] if failed else PHASES, schedule(group["index"], block)):
            attempts = [r for r in rows if (r["phase"], r["block"]) == (phase, block)]
            for arm in order:
                if arm not in disabled:
                    expected.append((block, phase, arm))
            for row in attempts:
                require(row["ns"] > 0 and row["key"] == key, "Missing latency")
                if not failed:
                    require(row["revision"] == group["references"][PHASES.index(phase) % 2][0],
                            "Mismatched input")
                if row["outcome"] not in ("ok", "external-trace"):
                    disabled.add(row["arm"])
                else:
                    if row["outcome"] == "external-trace":
                        require(row["arm"] in EXTERNAL, "Wrong trace classification")
                    require(not failed and row["passes"] > 0 and row["rss"] > 0 and
                            row["final_read"] and row["write_order"] and row["state"] >= 0 and
                            0 <= row["guard_ns"] <= row["ns"] and 0 <= row["repeat_ns"] <= row["ns"] and
                            0 <= row["resumed"] <= row["passes"] and row["evidence"] and
                            row["bytes"] in ("identical", "xref-id-only") and
                            not row.get("differences"), "Unverified outcome")
                    if row["arm"] not in ("resume", "both"):
                        require(not row["resumed"], "Invalid hit")
            if not failed:
                stock, = [r for r in attempts if r["arm"] == "stock" and r["outcome"] == "ok"]
                for row in attempts:
                    if row["outcome"] in ("ok", "external-trace"):
                        # The cross-directory PDF ID can differ. Its pixels,
                        # warnings and generated file hashes must still match.
                        require(row["visual"] and all(row[k] == stock[k] for k in
                                ("visual", "warnings", "generated", "outputs")), "Changed delivery")
                    if row["outcome"] == "external-trace":
                        require(any(row[k] != stock[k] for k in ("write_order", "final_read", "passes")),
                                "No external discrepancy")
                    if row["outcome"] == "ok":
                        require(row["write_order"] == stock["write_order"] and
                                row["final_read"] == stock["final_read"] and
                                row["passes"] == stock["passes"], "Incomplete pass evidence")
                        if row["arm"] not in EXTERNAL:
                            require(row["evidence"] == stock["evidence"], "Lost native evidence")
    require([(r["block"], r["phase"], r["arm"]) for r in rows] == expected, "Unbalanced order")


def paired(groups, phases, common=False):
    cohorts = []
    for project in groups:
        if "reference_failure" in project:
            continue
        stages = [r for r in project["rows"] if r["phase"] in phases and r["outcome"] == "ok"]
        present = {a for a in ARMS if sum(r["arm"] == a for r in stages) == 2*len(phases)}
        if common and len(present) != len(ARMS):
            continue
        for arm in present:
            for block in (0, 1):
                runs = [r for r in stages if r["block"] == block and r["arm"] == arm]
                costs = project["overhead"][str(block)][arm]
                total = sum(r["ns"] for r in runs)
                if "first" in phases:
                    total += costs["open"]
                if "redo" in phases:
                    total += costs.get("close", 0)
                cohorts.append(dict(runs[0], ns=total/len(phases), rss=max(r["rss"] for r in runs),
                                    state=max(r["state"] for r in runs), passes=sum(r["passes"] for r in runs)))
    complete = {}
    for arm in ARMS[1:]:
        keys = {r["key"] for r in cohorts if r["arm"] == arm}
        complete[arm] = prior.compare([r for r in cohorts if r["key"] in keys], arm)
    return complete


def trace_coverage(attempts):
    """Preserve PDF-only evidence without using a mismatched trace as a timing pair."""
    rejected = [r for r in attempts if r["outcome"] == "external-trace"]
    return {phase: dict(count=len(rows), median_ms=median(r["ns"] for r in rows)/1e6)
            for phase in PHASES if (rows := [r for r in rejected if r["phase"] == phase])}


def analyze(reports):
    groups = []
    ids = None
    for report in reports:
        require(report["finished"] and not report["engine"]["audit"] and not report["v2"]["audit"]
                and report["engine"]["inputs"]["reference"] == report["v2"]["inputs"]["reference"],
                "Mismatched engines")
        identity = [report[k] for k in ("engine", "v2", "external", "arch", "trees", "format")]
        ids = ids or identity
        require(identity == ids, "Changed binaries or host")
        groups.extend(report["groups"])
    require(groups and len({p["id"] for p in groups}) == len(groups) == len({p["index"] for p in groups}),
            "Duplicate project")
    for p in groups:
        validate(p)
    result = {"count": len(groups), "failed": {p["id"]: p["reference_failure"] for p in groups
                                               if "reference_failure" in p}}
    # This subset is descriptive. Performance claims use every eligible
    # manuscript, including full fallbacks. Select once for the whole session.
    restored = [p for p in groups if "reference_failure" not in p and
                all(sum(r["arm"] == a and r["outcome"] == "ok" and r["resumed"] > 0
                        and r["phase"] != "first" for r in p["rows"]) == 6
                    for a in ("resume", "both"))]
    result["restored"] = [p["id"] for p in restored]
    for name, phases in (("first", ("first",)), ("edit", ("edit",)), ("sustained", PHASES[1:]),
                         ("session", PHASES)):
        result[name] = paired(groups, phases)
        result[name+"_common"] = paired(groups, phases, True)
        result[name+"_restored"] = paired(restored, phases)
    for arm in ARMS:
        attempts = [r for p in groups for r in p["rows"] if r["arm"] == arm]
        ok = [r for r in attempts if r["outcome"] == "ok"]
        edits = [r for r in ok if r["phase"] != "first"]
        closes = [b[arm]["close"] for p in groups if "reference_failure" not in p
                  for b in p["overhead"].values()
                  if "close" in b.get(arm, {})]
        result[arm] = dict(outcomes=Counter(r["outcome"] for r in attempts),
                           excluded=trace_coverage(attempts),
                           first_reasons=Counter(s for r in ok if r["phase"] == "first" for s in r["reasons"]),
                           passes=sum(r["passes"] for r in ok), edits_passes=sum(r["passes"] for r in edits),
                           first_bytes=Counter(r["bytes"] for r in ok if r["phase"] == "first"),
                           edit_bytes=Counter(r["bytes"] for r in edits),
                           changes=len(edits), resumed=sum(r["resumed"] > 0 for r in edits),
                           reasons=Counter(s for r in edits for s in r["reasons"]),
                           guard_ms=sum(r["guard_ns"] for r in edits)/max(1, len(edits))/1e6,
                           repeat_ms=(sum(r["repeat_ns"] for r in edits)/len(edits)/1e6
                                      if edits and arm not in EXTERNAL else None),
                           close_ms=median(closes)/1e6 if closes else None,
                           rss_kib=max((r["rss"] for r in ok), default=0),
                           state=max((r["state"] for r in ok), default=0))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path)
    args = parser.parse_args()
    print(json.dumps(analyze([json.loads(p.read_text()) for p in args.reports]), indent=2))
