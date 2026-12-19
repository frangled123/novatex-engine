#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Join startup probes, strict measurements and the separate cache post-mortem."""
import argparse
import json
from pathlib import Path
import re
from statistics import mean, median

if __package__:
    from . import boot_cost, delivery_results
else:
    import boot_cost
    import delivery_results

need, plan = boot_cost.need, boot_cost.prior.plan


def digest(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def check_evidence(row, prior):
    """Use the frozen first revision. A second request keeps its auxiliaries."""
    revision, pages, _, visual, _ = prior["references"][0]
    read, writes = row.get("read"), row.get("writes")
    need(all(digest(row.get(k)) for k in ("revision", "visual", "evidence")) and
         row["revision"] == revision and row["visual"] == visual and
         type(row.get("pages")) is int and row["pages"] == pages > 0, "Different manuscript or PDF")
    # The external and ordered read digests can include temporary paths.
    # Only compare their values within this experiment and cache population.
    _, _, original, sequence = prior["receipts"][0]
    need(isinstance(read, list) and len(read) == 5 and all(map(digest, read[:2])) and
         all(type(n) is int and n >= 0 for n in read[2:]) and read[2] >= max(1, *read[3:]) and
         read[2:] == original[2:], "Invalid final reads")
    count = len(prior["audit"][0][5])
    passes = 1 if row["phase"] else count
    need(writes and writes == sequence[:len(sequence)//count] * passes, "Invalid per-pass writes")
    return passes


def compare(cost):
    modes = boot_cost.MODES
    need(cost["complete"] is True and cost["build"]["audit"] is False and tuple(cost["arms"]) == modes,
         "Wrong arms")
    origin = Path(__file__).resolve().parents[1]/"benchmarks/general/arena.json"
    previous = {g["id"]: g for g in json.loads(origin.read_text())["warm"]}
    first, inputs = {}, {}
    totals = {}
    seen = set()
    for row in cost["rows"]:
        cold, key, phase, block = (row[k] for k in ("cold", "id", "phase", "block"))
        need(type(cold) is bool and type(block) is int and block in (0, 1) and type(phase) is int,
             "Invalid request coordinates")
        index = (len(boot_cost.WARM)+boot_cost.COLD.index(key)) if cold else boot_cost.WARM.index(key)
        slot = key, cold, phase
        need((slot, block) not in seen and 0 <= phase <= (0 if cold else 1), "Repeated or invalid request")
        seen.add((slot, block))
        order = plan.schedule(index, block, modes)[phase]
        need(isinstance(row.get("results"), list) and
             all(isinstance(v, list) and len(v) == 5 for v in row["results"]) and
             [v[0] for v in row["results"]] == order, "Different order")
        count = check_evidence(row, previous[key])
        need(inputs.setdefault((key, cold), row["read"]) == row["read"], "Changed input order")
        identity = [row[k] for k in ("revision", "visual", "pages", "evidence", "read", "writes")]
        need(first.setdefault(slot, identity) == identity, "Unpaired evidence")
        ns = {}
        for arm, t, rss, diff, passes in row["results"]:
            need(type(t) is int and type(rss) is int and rss > 0 and diff in ("identical", "xref-id-only")
                 and isinstance(passes, list) and len(passes) == count and
                 all(type(n) is int and n > 0 for n in passes) and sum(passes) <= t, "Incomplete timing")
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
