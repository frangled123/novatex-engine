#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Join startup probes, strict measurements and the separate cache post-mortem."""
import argparse
import json
from pathlib import Path
from statistics import mean, median

if __package__:
    from . import boot_cost, delivery_results
else:
    import boot_cost
    import delivery_results

need, plan = boot_cost.need, boot_cost.prior.plan


def compare(cost):
    modes = boot_cost.MODES
    need(cost["complete"] and not cost["build"]["audit"] and tuple(cost["arms"]) == modes, "Wrong arms")
    first = {}
    totals = {}
    seen = set()
    for row in cost["rows"]:
        cold, key, phase, block = (row[k] for k in ("cold", "id", "phase", "block"))
        index = (len(boot_cost.WARM)+boot_cost.COLD.index(key)) if cold else boot_cost.WARM.index(key)
        slot = key, cold, phase
        need((slot, block) not in seen and 0 <= phase <= (0 if cold else 1), "Repeated or invalid request")
        seen.add((slot, block))
        order = plan.schedule(index, block, modes)[phase]
        need([v[0] for v in row["results"]] == order, "Different order")
        identity = [row[k] for k in ("revision", "visual", "pages", "evidence", "read", "writes")]
        need(first.setdefault(slot, identity) == identity, "Unpaired evidence")
        ns = {}
        for arm, t, rss, diff, passes in row["results"]:
            need(0 < sum(passes) <= t and min(passes) > 0 and rss > 0 and diff in ("identical", "xref-id-only")
                 and len(passes) == len(row["results"][0][4]), "Incomplete timing")
            ns[arm] = t
        stage = "cold" if cold else "again" if phase else "first"
        for arm in modes[1:]:
            totals.setdefault(stage, {}).setdefault(arm, {}).setdefault(key, []).append(
                [ns["stock"], ns["off"], ns[arm]])
    need(len(seen) == 4*len(boot_cost.WARM)+2*len(boot_cost.COLD), "Missing paired experiment")
    answer = {}
    for stage, methods in totals.items():
        for arm, groups in methods.items():
            paired = [[mean(x) for x in zip(*rows)] for rows in groups.values()]
            ratios = [a/c for a, _, c in paired]
            answer.setdefault(stage, {})[arm] = dict(projects=list(groups), ratios=ratios,
                mean_speed=mean(ratios), median_speed=median(ratios), slower=sum(x<1 for x in ratios),
                change_ms=mean((c-a)/1e6 for a, _, c in paired),
                vs_off_ms=mean((c-b)/1e6 for _, b, c in paired))
    return answer


def join(args):
    def read(p, name="proof.json"):
        return json.loads((p/name).read_text())
    checks, modes, cost = read(args.check), read(args.modes), read(args.cost, "cost.json")
    need(checks["complete"] and modes["complete"] and checks["build"] == modes["build"] and
         checks["build"]["audit"] and checks["build"]["inputs"] == cost["build"]["inputs"] and
         checks["build"]["generated"]["data"] == cost["build"]["generated"]["data"], "Mixed boot engines")
    report = dict(cost=cost, audit=checks["build"], modes=modes["modes"], prototypes=read(args.prototypes),
                  fonts=read(args.fonts, "fonts.json"), projects={})
    for name, case in checks["results"].items():
        samples = [s for row in case["rows"] if row["arm"] == "checkpoint" for s in row["samples"]]
        report["projects"][name] = dict(audit=delivery_results.audit(case),
            startup=[[s["startup"], s.get("boot"), s["order"]] for s in samples])
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("check", "modes", "cost", "prototypes", "fonts", "read", "output"):
        parser.add_argument("--"+name, type=Path)
    args = parser.parse_args()
    report = json.loads(args.read.read_text()) if args.read else join(args)
    print(json.dumps(compare(report["cost"]), indent=2))
    if args.output:
        args.output.write_text(json.dumps(report, separators=(",", ":"))+"\n")
