#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Check receipts and recompute project-weighted paired results without TeX."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import mean

if __package__:
    from . import arena_results, delivery_results as old, verify_adaptive24 as audit, witness_results as proof
else:
    import arena_results
    import delivery_results as old
    import verify_adaptive24 as audit
    import witness_results as proof

need = old.require
PHASES = {**old.PHASES, "tail": [1]}


def decisions(case):
    rows = case["rows"]
    reject = rows[0].get("outcome")
    data = dict(rows=rows, completed=True)
    if reject:
        data["unsupported"] = reject
    checked = old.audit(data)
    need(case["audit"] == checked, "Changed audit path")
    result = dict(index=case["index"], group=case["group"], audit=checked, reap=case.get("reap_ns"),
                  failed=reject, controls=[], launches=[])
    if reject:
        return result
    n = len(checked)
    for i in range(n):
        clean, stock, candidate = rows[i], rows[i+n], rows[i+2*n]
        for row in (clean, stock, candidate):
            proof.check_receipt(proof.receipt(row), row["passes"], row["visual"], row["pages"])
        need(proof.receipt(stock) == proof.receipt(candidate) and stock["pdf"] == candidate["pdf"]
             and stock["generated"] == clean["generated"], "Unmatched historical evidence")
        result["controls"].append([clean["pdf"], proof.receipt(clean), proof.receipt(stock)])
        result["launches"].append([audit.check(s) for s in candidate["samples"]])
    return result


def collect(reports, replacement=None):
    records, pilot = {}, {}
    for report in reports + ([replacement] if replacement else []):
        need(report["complete"] and all(report[k] == reports[0][k] for k in ("binary", "format", "trees")),
             "Incomplete or mixed evidence")
        for key, case in report["cases"].items():
            if report is replacement:
                need(key in records and [r[:3] for r in records[key]["audit"]] ==
                     [r[:3] for r in case["audit"]], "Unrelated rerun")
                pilot[key] = records.pop(key)
            need(key not in records, "Duplicate case")
            records[key] = decisions(case)
    if replacement:
        need(all(s["choice"] not in ("recheck", "full") for k, v in records.items()
                 if k not in pilot and v["index"] < 71 for seq in v["launches"] for s in seq),
             "Old selector needs rerun")
    need(sorted(v["index"] for v in records.values()) == list(range(len(records))) and
         sum(bool(v["failed"]) for v in records.values()) == 6, "Wrong population")
    return dict(binary=reports[0]["binary"], format=reports[0]["format"], trees=reports[0]["trees"],
                cases=dict(sorted(records.items(), key=lambda p: p[1]["index"])), pilot=pilot)


def validate_case(case):
    checks, launches, controls = case["audit"], case["launches"], case["controls"]
    if case["failed"]:
        need(not controls and not launches and len(checks) == 1 and checks[0][2:] == [case["failed"]],
             "Failed case claimed a delivery")
        return
    need(len(checks) == len(launches) == len(controls) > 0, "Missing audit history")
    holders, denial = [], None
    for i, (row, seq, (pdf, clean, stock)) in enumerate(zip(checks, launches, controls)):
        _, revision, pages, result, tag, rounds = row
        need(all(proof.sha(h) for h in (revision, pdf, result)) and stock[0] == tag and
             clean[6] == stock[6] and len(seq) == len(rounds), "Lost control evidence")
        proof.check_receipt(clean, len(clean[2]), stock[4], pages)
        proof.check_receipt(stock, len(seq), stock[4], pages)
        for j, (path, sample) in enumerate(zip(rounds, seq)):
            resumed = path[0] in ("I", "B")
            fresh = sample["layout"] == "fresh"
            running = path[0] in ("B", "I", "F", "no-boundary") or bool(path[6])
            events = sample.get("events")
            need((sample["layout"] == "inherited") == resumed and ("init" in sample) == fresh and
                 sample["order"] == stock[2][j] and sample.get("retired") == path[6] and
                 (sample["choice"] == "full") == bool(sample["cause"]) == (path[0] == "previous-denial")
                 and (not sample["cause"] or sample["cause"] == denial), "Wrong audit decision")
            if fresh:
                layout, conversions = sample["init"]
                need(layout[:2] == [15385854, 243547] and len(layout) == 4 and min(layout) > 0
                     and conversions == [98718, 5251], "Invalid startup counters")
            if fresh or resumed:
                need(len(sample["dispatch"]) == 6 and all(map(proof.natural, sample["dispatch"])),
                     "Missing macro counters")
            denial = path[6] if sample["stop"] else None
            proof.check_execution(path, [events[k] for k in proof.EVENTS] if events else None,
                                  holders, pages, i == 0, j == len(seq)-1, running)


def check_history(data):
    if __package__:
        from . import corpus24
    else:
        import corpus24
    cases = data["cases"]
    prior = read(corpus24.prior.DATA/"delivery23.json")["warm"]
    screen = corpus24.registration()
    order = [p["id"] for p in prior] + list(screen["entries"])
    need(len(cases) == len(order) == 74 and set(cases) == set(order), "Missing project")
    for i, key in enumerate(order):
        case = cases[key]
        validate_case(case)
        need(case["index"] == i, "Wrong project identity")
        if i < len(prior):
            p = prior[i]
            need(case["group"] == p["group"] and case["failed"] == p["failed"] and
                 [a[:3] for a in case["audit"]] == [a[:3] for a in p["audit"]], "Lost earlier case")
            for (_, _, current), (before, _) in zip(case["controls"], p["activity"]):
                need(current[1] == before[1] and current[4:] == before[4:], "Historical drift")
        else:
            need(case["group"] == screen["entries"][key]["group"] and
                 [[a[2], len(c[1][2]), c[1][4], a[1]] for a, c in zip(case["audit"], case["controls"])]
                 == screen["qualified"][key], "Different screened edits")
    for key, pilot in data["pilot"].items():
        validate_case(pilot)
        need([a[:3] for a in pilot["audit"]] == [a[:3] for a in cases[key]["audit"]], "Wrong pilot")


def validate_launch(path, launch, arm, stateless):
    if arm in stateless:
        need(len(launch) == 2 and launch[0] == "exec" and launch[1] > 0 and path == "F",
             "A stateless arm restored or lacks evidence")
        return
    (loader, rss, boot, decision, cause, denied, stop, selection, guard, check, reap, memory,
     enabled, arena, inflate) = launch
    resumed = path in ("B", "I")
    need(rss > 0 and loader in ("fresh", "inherited", "off") and
         (loader == "inherited") == resumed and guard >= 0, "Invalid loader evidence")
    if arm in ("ABauto", "ABfixed"):
        need(loader == boot and enabled == (loader != "off") and not arena and inflate == "off" and
             decision in ("try", "fixed", "recheck", "full", "refused") and
             min(selection, check, reap, memory, stop) >= 0 and
             (decision == "full") == bool(cause) == (path == "previous-denial") and
             (decision != "full" or not (stop or memory or denied)) and
             (decision != "fixed" or arm == "ABfixed") and
             (arm != "ABfixed" or (not selection and decision in ("refused", "fixed"))) and
             (not denied or not memory), "Contradictory policy receipt")
    else:
        need(loader == inflate and decision is None, "Unexpected historical policy")
        proof.dispatch(path, arm, [enabled, arena, inflate, boot, denied, memory])


def pack(report, cases, arms, stateless):
    need(report["complete"] and list(arms) == report["arms"], "Changed timing population")
    groups = []
    for group in report["groups"]:
        case = cases[group["id"]]
        need(case["index"]+int(report["repeat"]) == group["index"] and case["group"] == group["group"],
             "Wrong order or cohort")
        row = old.compact(group, case["audit"], report["cold"], arms=arms, stateless=stateless)
        row.update(rounds=[], receipts=[],
                   pdf_manifest=proof.digest([r["pdf_sha256"] for r in group["rows"]]))
        for original in group["rows"]:
            need(len(original["dispatch"]) == original["passes"], "Missing dispatch")
            for launch, (_, path, why) in zip(original["dispatch"], original["passes_detail"]):
                validate_launch(why or old.PATHS[path], launch, original["arm"], stateless)
            if original["arm"] == "stock":
                receipt = proof.receipt(original)
                if not report["cold"]:
                    proof.check_receipt(receipt, original["passes"], original["visual"], original["pages"])
                row["receipts"].append(receipt)
            row["rounds"].append([[s[0] for s in original["passes_detail"]], original["dispatch"],
                                  original["published"]])
        groups.append(row)
    return groups


def contrasts(groups, arms, phases, baseline, cold=False):
    data = arena_results.compare(groups, phases, baseline=baseline, targets=arms, arms=arms, cold=cold)
    for key, row in data.items():
        values = []
        for g in groups:
            totals = []
            for arm in (baseline, key):
                times = []
                for block in g["blocks"]:
                    start, end = block["costs"][arms.index(arm)]
                    ns = sum(next(r[2] for r in block["steps"][i] if r[0] == arm) for i in phases)
                    ns += (start if 0 in phases else 0) + (end if cold or 3 in phases else 0)
                    times.append(ns/(1 if len(phases) == 4 else len(phases)))
                totals.append(mean(times))
            values.append((totals[1]-totals[0])/1e6)
        row["delta_ms"] = round(mean(values), 4)
        row["ci_ms"] = [round(s, 4) for s in old.stats.prior.interval(values)] if len(values) > 1 else None
        row.pop("projects")
    return data


def validate_timing(group, cases, arms, cold, repeat):
    case = cases[group["id"]]
    need(group["index"] == case["index"]+int(repeat) and group["group"] == case["group"] and
         len(group["blocks"]) == 2 and not case["failed"], "Wrong timing subject")
    old.revisions(group, case["audit"], cold)
    count = 1 if cold else 4
    need(len(group["receipts"]) == 2*count and len(group["rounds"]) == 2*count*len(arms),
         "Missing timing receipts")
    need(group["receipts"][:count] == group["receipts"][count:], "Changed reversal")
    need(proof.digest([v[2] for v in group["rounds"]]) == group["pdf_manifest"],
         "Different published PDFs")
    audited = [c[2] for a, c in zip(case["audit"], case["controls"])
               if a[0] not in ("unchanged", "undo", "redo")]
    launches, receipts = iter(group["rounds"]), iter(group["receipts"])
    stateless = [a for a in arms if not a.startswith("AB")]
    for number, block in enumerate(group["blocks"]):
        prior_denial = None
        need(len(block["costs"]) == len(arms) and len(block["steps"]) == count,
             "Incomplete timing block")
        for a, (opening, closing) in zip(arms, block["costs"]):
            need(opening >= 0 and closing >= 0 and (a in stateless or closing > 0), "Session budget")
        for phase, (step, order) in enumerate(zip(block["steps"], old.plan.schedule(group["index"], number, arms))):
            need([r[0] for r in step] == order, "Changed run order")
            receipt = next(receipts)
            control = audited[phase]
            proof.check_receipt(receipt, len(control[2]), control[4], group["references"][phase][1])
            need(receipt[1] == control[1] and receipt[4:] == control[4:] and
                 (cold or receipt[4] == group["references"][phase][3]), "Unmatched audit")
            for a, ok, ns, passes, rss, state, guard, rerun, publish, paths, tag in step:
                timings, evidence, pdf = next(launches)
                need(cold or (pdf == group["references"][phase][4]) == (ok == "="),
                     "Published bytes do not match comparison")
                need(ok in ("=", "id") and proof.sha(pdf) and tag == receipt[0][:16] and
                     len(receipt[2]) == len(timings) == len(evidence) == len(paths) == passes > 0 and
                     all(t > 0 for t in timings) and rerun == sum(timings[1:]) and
                     0 <= guard <= sum(timings) <= ns-publish and state >= 0 and
                     rss == max(x[1] for x in evidence) and (not state or a not in stateless),
                     "Invalid pass accounting")
                old.plan.native_cost(a, phase == 0, paths, ns, guard, rerun, publish)
                for path, launch in zip(paths, evidence):
                    validate_launch(path, launch, a, stateless)
                    if a == "ABauto":
                        need(not launch[4] or launch[4] == prior_denial, "Unobserved denial")
                        prior_denial = launch[5] if launch[6] else None


def summarize(data):
    if __package__:
        from . import measure24
    else:
        import measure24
    check_history(data)
    arms, cases = data["arms"], data["cases"]
    need(tuple(arms) == measure24.ARMS and tuple(data["fields"]) == old.FIELDS,
         "Different timing design")
    summary = {}
    for label in ("previous", "external", "prescreened"):
        group = [p for p in cases.values() if not p["failed"] and
                 ("previous" if p["index"] < 71 else p["group"]) == label]
        if not group:
            continue
        visits = [s for g in group for seq in g["launches"] for s in seq]
        used = [any(step[0] == "B" for r in g["audit"] for step in r[5]) for g in group]
        summary[label] = dict(eligible=len(group), body=sum(used), revisions=sum(len(g["audit"]) for g in group),
                              launches=len(visits), decisions=Counter(s["choice"] for s in visits),
                              loading=Counter(s["layout"] for s in visits),
                              passes=Counter(p[0] for g in group for a in g["audit"] for p in a[5]),
                              edit_starts=Counter(a[5][0][0] for g in group for a in g["audit"][1:]),
                              denied=Counter(s["retired"] for s in visits if s.get("retired")))
    for label in ("warm", "repeat", "cold"):
        group = data.get(label)
        if not group:
            continue
        cold = label == "cold"
        need(len(group) == len({g["id"] for g in group}), "Repeated project")
        for g in group:
            validate_timing(g, cases, arms, cold, label == "repeat")
        runs = summary[label] = {}
        for name, phases in PHASES.items():
            if cold and name != "first":
                continue
            selected = group if name != "tail" else [g for g in group if g["id"] in data["tail"]]
            if selected:
                runs[name] = contrasts(selected, arms, phases, "stock", cold)
        if not cold:
            for base in ("ZL", "ZL24", "ABZ", "ABfixed"):
                runs[base] = contrasts(group, arms, PHASES["session"], base)
            runs["individual"] = {}
            diverged = Counter()
            selection, expose, release, guard, closing = [], [], [], [], []
            for g in group:
                runs["individual"][g["id"]] = {
                    key: row["speed"][0] for key, row in
                    contrasts([g], arms, PHASES["session"], "stock").items()}
                records = iter(g["rounds"])
                for block in g["blocks"]:
                    closing.append(block["costs"][arms.index("ABauto")][1])
                    for step in block["steps"]:
                        fixed = next(r[9] for r in step if r[0] == "ABfixed")
                        for r in step:
                            _, launches, _ = next(records)
                            if r[0] != "ABauto":
                                continue
                            need(len(launches) == len(fixed), "Unpaired policy comparison")
                            for f, a, launch in zip(fixed, r[9], launches):
                                if launch[3] == "full":
                                    diverged["skipped"] += 1
                                    diverged["missed"] += int(f in ("I", "B"))
                                diverged["retired"] += bool(launch[5])
                                diverged["lost_body"] += int(f == "B" and a != "B")
                                diverged["lost_init"] += int(f == "I" and a != "I")
                                selection.append(launch[7])
                                expose.append(launch[9])
                                release.append(launch[10])
                                guard.append(launch[8])
            costs = dict(select=selection, preflight=expose, reclaim=release, guard=guard, close=closing)
            runs["policy"] = dict(diverged, passes=len(selection), costs_us={
                k: old.stats.values([x/1000 for x in values]) for k, values in costs.items()})
    return summary


def read(path):
    return json.loads(path.read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path)
    parser.add_argument("--proof", action="append", type=Path)
    parser.add_argument("--replacement", type=Path)
    parser.add_argument("--measurement", action="append", type=Path)
    parser.add_argument("--tail", action="append", default=[])
    args = parser.parse_args()
    if args.proof:
        if __package__:
            from . import measure24
        else:
            import measure24
        data = collect([read(p/"proof.json") for p in args.proof],
                       read(args.replacement/"proof.json") if args.replacement else None)
        data.update(arms=measure24.ARMS, fields=old.FIELDS, tail=args.tail)
        check_history(data)
        for p in args.measurement or []:
            report = read(p/"measurements.json")
            for k in ("builds", "trees", "format", "host"):
                need(report[k] == data.setdefault(k, report[k]), "Mixed dependencies")
            kind = "cold" if report["cold"] else "repeat" if report["repeat"] else "warm"
            items = data.setdefault(kind, [])
            for group in pack(report, data["cases"], measure24.ARMS, measure24.FLAGS):
                validate_timing(group, data["cases"], measure24.ARMS, report["cold"], report["repeat"])
                items.append(group)
            need(len({g["id"] for g in items}) == len(items), "Duplicated timing weights")
        with args.result.open("x") as f:
            packed = json.JSONEncoder(ensure_ascii=False, separators=(",", ":")).encode
            f.write("{\n")
            parts = []
            for key, value in data.items():
                if key in ("cases", "pilot"):
                    text = "{\n"+",\n".join(packed(k)+":"+packed(v) for k, v in value.items())+"\n}"
                elif key in ("warm", "repeat", "cold"):
                    text = "[\n"+",\n".join(packed(g) for g in value)+"\n]"
                else:
                    text = packed(value)
                parts.append(packed(key)+":"+text)
            f.write(",\n".join(parts)+"\n}\n")
    print(json.dumps(summarize(read(args.result)), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
