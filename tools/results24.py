#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Check receipts and recompute project-weighted paired results without TeX."""
import argparse
from collections import Counter
from functools import cache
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
IDENTITY = ("binary", "builds", "format", "trees", "host")
SERIES = ("warm", "cold", "repeat")
EVIDENCE = "0f4b1105afe7868c8e7e25eb26814f4fb0af04639142935bf3b783c8768ffc48"
PREFLIGHT = (audit.adaptive24.FULL - {"previous-denial"}) | {
    "unreviewed", "local-package", "clock", "open-input-set", "input-layout", "non-private",
    "unstaged", "open-search-set", "recorder-changed", "recorder-lost", "font-lost",
    "cache-unavailable", "project-changed", "observation-lost"}
AFTER_PREFLIGHT = {"search-changed", "dependency-changed", "watch-unavailable", "observation-lost"}
# DENY messages emitted by build_witness.py and the private Lua wrappers.
DENIALS = {"clock-scan", "random-expansion", "callback-change", "callback-io", "opaque-reader",
           "volatile-input", "lua-input", "opaque-input", "unknown-output", "lua-file", "lua-random",
           "lua-time", "lua-clock", "lua-environment", "lua-pipe", "lua-exec", "lua-remove",
           "lua-rename", "lua-temporary", "lua-locale"}


@cache
def frozen_record():
    return proof.corpus.read(proof.corpus.DATA/"evidence24.json", EVIDENCE)


def pdf_binding(case, triples):
    return proof.digest([case["index"], case["group"], triples])


def registration(data, reports, replacement):
    """Bind each project's ordered revisions to all three original PDF digests."""
    need(all(data.get(k) for k in SERIES), "Registration requires all three timing series")
    original = {k: v for report in reports for k, v in report["cases"].items()}
    updates = replacement["cases"] if replacement else {}
    record = {k: data[k] for k in (*IDENTITY, "tail")}
    record.update({k: [g["id"] for g in data[k]] for k in SERIES})
    for label, source in (("cases", original | updates), ("pilot", {k: original[k] for k in updates})):
        entries = record[label] = {}
        for key, case in sorted(source.items(), key=lambda p: p[1]["index"]):
            if data[label][key]["failed"]:
                continue
            rows, n = case["rows"], len(case["audit"])
            triples = [[c["edit"], c["revision"], c["pdf"], s["pdf"], a["pdf"]]
                       for c, s, a in zip(rows[:n], rows[n:2*n], rows[2*n:])]
            entries[str(case["index"])] = pdf_binding(case, triples)
    return record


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
        for row, role in zip((clean, stock, candidate), ("clean", "stock", "checkpoint")):
            need(row["arm"] == role and proof.sha(row["pdf"]), "Missing or misplaced PDF")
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


def validate_case(case, *, frozen=True, pilot=False):
    checks, launches, controls = case["audit"], case["launches"], case["controls"]
    need(proof.natural(case["index"]), "Invalid project index")
    if frozen:
        expected = frozen_record()["pilot" if pilot else "cases"].get(str(case["index"]))
        # The compact audit stores one digest for the equal stock/checkpoint
        # pair. Compare both slots with the commitment made from three raw PDFs.
        triples = [[a[0], a[1], c[0], a[3], a[3]] for a, c in zip(checks, controls)]
        need(expected == (None if case["failed"] else pdf_binding(case, triples)),
             "Changed frozen PDF history")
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
            enabled = policy(path[0], sample["choice"], sample["cause"], sample.get("retired"),
                             sample["stop"], sample["select_ns"], False, denial)
            clocks = sample["validation"]
            budget(path[0], sample["ns"], sample["guard"], sample["select_ns"],
                   clocks["preflight_ns"], clocks["reap_ns"], sample.get("retired"))
            need(sample["layout"] == (("inherited" if resumed else "fresh") if enabled else "off")
                 and ("init" in sample) == fresh and ("dispatch" in sample) == enabled and
                 sample["order"] == stock[2][j] and sample.get("retired") == path[6], "Wrong audit decision")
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


def check_history(data, *, frozen=True):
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
        validate_case(case, frozen=frozen)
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
    if frozen:
        need(set(data["pilot"]) == {order[int(i)] for i in frozen_record()["pilot"]}, "Lost pilot")
    for key, pilot in data["pilot"].items():
        validate_case(pilot, frozen=frozen, pilot=True)
        need(key in cases and all(pilot[k] == cases[key][k] for k in ("index", "group", "failed")) and
             [a[:3] for a in pilot["audit"]] == [a[:3] for a in cases[key]["audit"]], "Wrong pilot")


def policy(path, decision, cause, denied, stop, selection, fixed, prior):
    resumed = path in ("B", "I")
    executing = resumed or path in ("F", "no-boundary") or denied is not None
    if denied is not None:
        reason = denied if denied in ("unknown-output", "unobservable-dependency") else "dynamic"
        need(isinstance(denied, str) and denied and (resumed or path == reason), "Wrong retirement")
    if decision == "full":
        need(path == "previous-denial" and cause and cause == prior, "Unobserved denial")
    else:
        need(path != "previous-denial" and cause is None, "Unrelated predictor")
    if decision == "recheck":
        need(prior and not resumed, "Rechecked without a hint")
    # An observation or watch can still fail after preflight has accepted.
    if decision == "refused":
        need(not executing and path in PREFLIGHT, "Refusal after launch")
    elif decision != "full":
        need((executing or path in AFTER_PREFLIGHT) and decision in (("fixed",) if fixed else ("try", "recheck")),
             "Wrong checkpoint action")
    need(proof.natural(stop) and stop <= proof.MAX_INPUT and (not stop or denied in DENIALS) and
         (not fixed or (decision in ("fixed", "refused") and not stop)) and
         bool(selection) == (bool(stop) or decision in ("full", "recheck")), "Invalid selection")
    return executing or path in audit.adaptive24.FULL


def budget(path, duration, guard, selection, check, reap, denied):
    # Selection and the superclass's preflight are disjoint inside guard.
    # An empty stack can be closed outside guard, even when DENY later
    # replaces no-boundary with a runtime refusal in Reviewed.run().
    outside = path == "no-boundary" or (denied and path in ("dynamic", "unknown-output"))
    need((denied is None or denied in DENIALS or denied == "unobservable-dependency") and
         all(map(proof.natural, (duration, guard, selection, check, reap))) and duration > 0 and
         selection + check <= guard <= duration and
         selection + check + reap <= (duration if outside else guard), "Invalid pass clocks")


def validate_launch(path, launch, arm, stateless, duration=None, prior=None):
    if arm in stateless:
        need(len(launch) == 2 and launch[0] == "exec" and proof.natural(launch[1]) and
             launch[1] > 0 and path == "F",
             "A stateless arm restored or lacks evidence")
        return 0
    (loader, rss, boot, decision, cause, denied, stop, selection, guard, check, reap, memory,
     enabled, arena, inflate) = launch
    resumed = path in ("B", "I")
    need(proof.natural(rss) and rss > 0 and type(enabled) is type(arena) is bool and
         loader == (("inherited" if resumed else "fresh") if enabled else "off") and
         proof.natural(memory) and memory <= audit.adaptive24.dep.LIMIT and
         (not memory or (path in ("B", "I", "F") and denied is None)), "Invalid loader evidence")
    if arm in ("ABZ", "ABKZ"):
        need(check is reap is None, "Unexpected observer clocks")
        check = reap = 0
    if arm in ("ABauto", "ABfixed"):
        candidate = policy(path, decision, cause, denied, stop, selection, arm == "ABfixed", prior)
        need(loader == boot and enabled == candidate and not arena and inflate == "off",
             "Contradictory policy receipt")
    else:
        need((path in ("B", "I", "F", "no-boundary") or path in PREFLIGHT or path in AFTER_PREFLIGHT)
             and loader == inflate and decision is cause is stop is selection is None,
             "Unexpected historical policy")
        proof.dispatch(path, arm, [enabled, arena, inflate, boot, denied, memory])
        selection = 0
    budget(path, duration, guard, selection, check, reap, denied)
    return guard


def pack(report, cases, arms, stateless):
    need(report["complete"] is True and list(arms) == report["arms"] and
         type(report["cold"]) is type(report["repeat"]) is bool, "Changed timing population")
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
            if original["arm"] == "stock":
                receipt = proof.receipt(original)
                if not report["cold"]:
                    proof.check_receipt(receipt, original["passes"], original["visual"], original["pages"])
                row["receipts"].append(receipt)
            row["rounds"].append([[s[0] for s in original["passes_detail"]], original["dispatch"],
                                  original["published"]])
        validate_timing(row, cases, arms, report["cold"], report["repeat"])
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
    need(not (cold and repeat) and proof.natural(group["index"]) and
         group["index"] == case["index"]+int(repeat) and group["group"] == case["group"] and
         len(group["blocks"]) == 2 and not case["failed"] and group["failed"] is None and
         (group.get("audit") == (None if cold else case["audit"])), "Wrong timing subject")
    old.revisions(group, case["audit"], cold)
    need(all(proof.sha(r[0]) and proof.natural(r[1]) and
             (cold or (proof.natural(r[2]) and proof.sha(r[4]))) for r in group["references"]),
         "Invalid revision reference")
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
        live = set()
        need(len(block["costs"]) == len(arms) and len(block["steps"]) == count,
             "Incomplete timing block")
        for a, (opening, closing) in zip(arms, block["costs"]):
            need(proof.natural(opening) and proof.natural(closing) and
                 (closing == 0 if a in stateless else closing > 0), "Session budget")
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
                proof.check_passes(a, phase == 0, timings, passes, paths, ns, rss, state, guard, rerun, publish)
                need(ok in ("=", "id") and proof.sha(pdf) and tag == receipt[0][:16] and
                     len(receipt[2]) == len(evidence) == passes, "Invalid pass accounting")
                elapsed = 0
                for path, launch, duration in zip(paths, evidence, timings):
                    elapsed += validate_launch(path, launch, a, stateless, duration, prior_denial)
                    need(path not in ("I", "B") or a in live, "No previous live holder")
                    if a not in stateless and path in ("F", "I", "B") and launch[5] is None:
                        live.add(a)
                    else:
                        live.discard(a)
                    if a == "ABauto":
                        prior_denial = launch[5] if launch[6] else None
                need(elapsed == guard and rss == max(x[1] for x in evidence) and state % 1024 == 0 and
                     bool(state) == (a in live), "Detached guard or memory total")


def check_inventory(data, frozen):
    need({"cases", "pilot", "arms", "fields"} <= data.keys(), "Incomplete report")
    if frozen:
        record = frozen_record()
        need(all(data.get(k) == record[k] for k in (*IDENTITY, "tail")), "Wrong frozen identities or tail")
        for k in SERIES:
            need(isinstance(data.get(k), list) and [g["id"] for g in data[k]] == record[k],
                 "Different frozen series "+k)
    else:
        need(proof.sha(data.get("binary")) and proof.sha(data.get("format")) and
             data.get("trees") and all(map(proof.sha, data["trees"])), "Missing audit identity")
        if any(data.get(k) for k in SERIES):
            builds, host = data.get("builds", {}), data.get("host")
            need(set(builds) == {"stock", "previous", "current", "recipe", "ledger"} and
                 all(map(proof.sha, builds.values())) and len({data["binary"], *builds.values()}) == 6 and
                 isinstance(host, list) and len(host) == 3 and all(isinstance(s, str) and s for s in host),
                 "Missing or mixed timing identities")
        tail = data.get("tail", [])
        need(len(tail) == len(set(tail)) and set(tail) <= {g["id"] for g in data.get("warm", [])},
             "Unmeasured tail")


def summarize(data, *, frozen=True):
    if __package__:
        from . import measure24
    else:
        import measure24
    check_inventory(data, frozen)
    check_history(data, frozen=frozen)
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
            selected = group if name != "tail" else [g for g in group if g["id"] in data.get("tail", [])]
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
    def unique(items):
        result = dict(items)
        need(len(result) == len(items), "Duplicate JSON key")
        return result
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path)
    parser.add_argument("--proof", action="append", type=Path)
    parser.add_argument("--replacement", type=Path)
    parser.add_argument("--measurement", action="append", type=Path)
    parser.add_argument("--tail", action="append", default=[])
    parser.add_argument("--trial", action="store_true", help="Read a new run without the frozen cohort")
    parser.add_argument("--evidence", type=Path, help="Export the registration from original raw shards")
    args = parser.parse_args()
    if not args.proof and (args.replacement or args.measurement or args.tail or args.evidence):
        parser.error("Export options require --proof")
    if args.proof:
        if __package__:
            from . import measure24
        else:
            import measure24
        reports = [read(p/"proof.json") for p in args.proof]
        replacement = read(args.replacement/"proof.json") if args.replacement else None
        data = collect(reports, replacement)
        data.update(arms=measure24.ARMS, fields=old.FIELDS, tail=args.tail)
        check_history(data, frozen=False)
        for p in args.measurement or []:
            report = read(p/"measurements.json")
            for k in ("builds", "trees", "format", "host"):
                need(report[k] == data.setdefault(k, report[k]), "Mixed dependencies")
            kind = "cold" if report["cold"] else "repeat" if report["repeat"] else "warm"
            items = data.setdefault(kind, [])
            items.extend(pack(report, data["cases"], measure24.ARMS, measure24.FLAGS))
            need(len({g["id"] for g in items}) == len(items), "Duplicated timing weights")
        check_inventory(data, frozen=False)
        if args.evidence:
            with args.evidence.open("x", encoding="utf-8", newline="\n") as f:
                json.dump(registration(data, reports, replacement), f, indent=1)
                f.write("\n")
        with args.result.open("x", encoding="utf-8", newline="\n") as f:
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
    result = summarize(read(args.result), frozen=not (args.proof or args.trial))
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
