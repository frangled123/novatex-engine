#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Portable paired single-store deliveries. Retain native per-pass wall times."""
import argparse
from collections import Counter
import json
import re
from itertools import chain
from pathlib import Path
from statistics import median

if __package__:
    from . import delivery_results as base, verify_arena
else:
    import delivery_results as base
    import verify_arena

require = base.require
ARMS = ("stock", "erased", "off", "AB", "FSD", "ABFSD", "K", "Z", "KZ", "newAB", "ABK", "ABKZ")
STATELESS = ("stock", "erased", "off", "FSD", "K", "Z", "KZ")
OPTIONS = dict(arms=ARMS, stateless=STATELESS)
COUNTERS = tuple(verify_arena.COUNTS)
AGAIN = frozenset(("logbook", "long", "bulletin", "technical", "numbering"))
INDEPENDENT = frozenset(("configuration", "numbering", "newsletter"))
EMPTY = frozenset(("long", "tide", "field", "caption", "bulletin"))


def activity(item):
    result = []
    for row in item["rows"]:
        if row["arm"] != "checkpoint":
            continue
        for sample in row.get("samples", []):
            c = sample.get("arena")
            require(("spans" in sample) == bool(c) and "runs" not in sample, "Detached kernel")
            if c:
                require([c["reads"], c["calls"]] == sample["spans"], "Mismatched counters")
                result.append([[c[k] for k in COUNTERS], sample.get("inflate")])
            else:
                require("inflate" not in sample, "Detached loader")
                result.append(None)
    return result


def check_activity(group):
    # Counts after a restore include the inherited prefix. Reconcile against
    # both halves of the witness and never add these as fresh instructions.
    passes = [] if group["failed"] else [p for r in group["audit"] for p in r[5]]
    require(len(passes) == len(group["activity"]), "Missing audited pass")
    for item, p in zip(group["activity"], passes):
        path, depth, _, _, _, execution, _ = p
        if item is None:
            require(not execution and path not in ("F", "I", "B", "no-aux", "no-boundary"),
                    "Unreported kernel")
            continue
        values, fmt = item
        require(len(values) == len(COUNTERS) and all(type(n) is int and n >= 0 for n in values),
                "Invalid counter")
        c = dict(zip(COUNTERS, values))
        require(c["calls"] == c["simple"]+c["guarded"]+c["templated"] and
                c["attempted"] >= c["reads"] >= c["scan_take"]+c["main_take"]+c["substitutions"] and
                c["published"] == c["reclaimed"]+c["live_slots"] and
                c["copies"] >= c["recycled"] >= c["reclaimed"] and
                min(c[k] for k in ("reads", "groups", "main_take", "scan_take", "reclaimed")) > 0 and
                ((path == "no-aux" and not execution) or
                 (execution and len(execution) == 6 and c["calls"] == execution[0]+execution[3])),
                "Inconsistent execution")
        require(fmt == (None if depth else [5582697, 15385854, 1235926, 9217136]),
                "Repeated or missing loader work")


def rejected_cold(report, identity, checks, diagnosis):
    """Keep the entire stopped prefix. An extra probe cannot restore eligibility."""
    require(not report["finished"] and report["cold"] and report["arms"] == list(ARMS) and
            all(report[k] == v for k, v in identity.items() if k != "isolated"), "Wrong stopped run")
    item, = report["groups"]
    rows = item["rows"]
    order = [(block, arm) for block in (0, 1) for arm in base.plan.schedule(item["index"], block, ARMS)[0]]
    require(item["cold"] and not item["completed"] and rows and
            [(r["block"], r["arm"]) for r in rows] == order[:len(rows)] and
            all(r["revision"] == checks[item["id"]][0][1] and r["ns"] > 0 for r in rows) and
            all(r["outcome"] == "ok" for r in rows[:-1]) and rows[-1]["outcome"] == "difference" and
            rows[-1]["differences"] == ["recorded external inputs"], "Incomplete cold rejection")
    return dict(id=item["id"], revision=rows[0]["revision"], differences=rows[-1]["differences"],
                attempts=rows, diagnosis=diagnosis)


def export(reports, proofs, repeats, stopped, diagnosis):
    proof_build, identity = None, None
    checks, kinds, counters = {}, {}, {}
    for proof in proofs:
        require(proof["complete"] and proof["inflate"] and proof["build"]["audit"] is True and
                not checks.keys() & proof["results"].keys(), "Incomplete or duplicate audit")
        proof_build = proof_build or proof["build"]
        require(proof["build"] == proof_build, "Different audit engines")
        for name, item in proof["results"].items():
            checks[name] = base.audit(item)
            kinds[name] = item["group"]
            counters[name] = activity(item)
    data = dict(fields=list(base.FIELDS), warm=[], cold=[], excluded=[],
                repeats=[], arms=list(ARMS), cold_arms=list(ARMS), counters=list(COUNTERS))
    for report, rerun in chain(((r, False) for r in reports), ((r, True) for r in repeats)):
        require(not (rerun and report["cold"]), "Unexpected repeated arm")
        require(report["finished"] and report["isolated"] and report["arms"] == list(ARMS),
                "Incomplete or mixed timing")
        meta = {k: report[k] for k in ("arch", "isolated", "format", "trees", "engine", "legacy", "frames")}
        identity = identity or meta
        require(identity == meta, "Changed binary or tree")
        for group in report["groups"]:
            require(kinds.get(group["id"]) == group["group"], "Mismatched project class")
            item = base.compact(group, checks[group["id"]], report["cold"], **OPTIONS)
            if not report["cold"]:
                item["activity"] = counters[group["id"]]
            # plan.verified has compared each complete evidence hash with
            # its paired stock. Keep that full receipt once for each step.
            item["receipts"] = [[r["evidence"], r["visual"], r["final_read"], r["write_order"]]
                                for r in group["rows"] if r["arm"] == "stock" and r["outcome"] == "ok"]
            item["rounds_ns"] = [[p[0] for p in r["passes_detail"]] for r in group["rows"]]
            data["repeats" if rerun else "cold" if report["cold"] else "warm"].append(item)
    require(identity and checks and checks.keys() == {g["id"] for g in data["warm"]}, "Lost proof")
    data["builds"] = dict(identity, audit=proof_build)
    data["excluded"].append(rejected_cold(stopped, identity, checks, diagnosis))
    for kind in ("warm", "cold", "repeats"):
        data[kind].sort(key=lambda g: g["index"])
    validate(data)
    return data


def check_receipts(group, warm, steps):
    """Bind compact receipts to the frozen audit. No PDF or path reconstruction."""
    receipts = group["receipts"]
    require(isinstance(receipts, list) and len(receipts) == (0 if group["failed"] else len(steps)),
            "Lost receipts")
    if group["failed"]:
        return
    def digest(s):
        return isinstance(s, str) and re.fullmatch("[0-9a-f]{64}", s) is not None

    refs = group["references"]
    width = len(refs)
    require(receipts[:width] == receipts[width:], "Changed receipt in reversed block")
    audited = [r for r in warm["audit"] if r[0] not in ("unchanged", "undo", "redo")]
    for n, (step, receipt) in enumerate(zip(steps, receipts)):
        i = n % width
        ref, original = refs[i], warm["references"][i]
        require(isinstance(receipt, list) and len(receipt) == 4, "Malformed receipt")
        evidence, visual, read, writes = receipt
        require(ref[:2] == original[:2] and digest(ref[0]) and
                (len(ref) == 2 or (ref[3] == visual and digest(ref[4]))) and
                visual == original[3] and digest(visual) and digest(evidence) and
                all(r[-1] == evidence[:16] for r in step), "Lost paired evidence")
        require(isinstance(read, list) and len(read) == 5 and all(map(digest, read[:2])) and
                all(type(v) is int and v >= 0 for v in read[2:]) and
                read[2] >= max(1, read[3], read[4]), "Invalid final read order")
        passes = len(audited[i][5])
        require(passes and all(type(r[3]) is int and r[3] == passes for r in step)
                and isinstance(writes, list) and writes == warm["receipts"][i][3]
                and all(isinstance(w, str) for w in writes), "Unmatched passes or writes")
        # All accepted projects in this archive write one stable sequence per pass.
        one = writes[:len(writes)//passes]
        require(len(one) >= 4 and writes == one * passes and one[0].endswith(".aux"),
                "Incomplete per-pass writes")
        stem = one[0][:-4]
        require(stem and not re.search(r"[/\\\x00]", stem) and
                one[-3:] == [stem+s for s in (".pdf", ".log", ".fls")] and
                one[1:-3] in ([], [stem+".out"], [stem+".toc"], [stem+".out", stem+".toc"],
                              [stem+".out", stem+".hd"]), "Invalid per-pass write order")


def validate(data):
    base.validate(data, cold_arms=ARMS, **OPTIONS)
    require(data["warm"] and len(data["excluded"]) == 1 and data["counters"] == list(COUNTERS),
            "Unexpected sample selection or counters")
    b = data["builds"]
    current, prior = b["engine"], b["frames"]
    require(current["erased"] == b["audit"]["erased"] == current["inputs"]["reference"] ==
            prior["inputs"]["reference"] and prior["inputs"]["format"] == b["format"] and
            prior["inputs"]["files"] and prior["inputs"]["files"].items() <= current["inputs"]["files"].items() and
            prior["ledger"] == current["ledger"] and prior["audit"] is False and
            all(isinstance(s, str) and len(s) == 64 and not set(s)-set("0123456789abcdef")
                for s in (current["inputs"]["decoder"], prior["binary"])) and
            prior["binary"] not in (current["binary"], current["erased"], b["legacy"]["binary"],
                                    b["audit"]["binary"]), "Invalid control identity")
    by_id = {g["id"]: g for g in data["warm"]}
    excluded, = data["excluded"]
    diag = excluded["diagnosis"]
    key = excluded["id"]
    index = by_id[key]["index"]
    row, = excluded["attempts"]
    require(key == row["key"] == diag["key"] == "bulletin" and diag["engine"] == current and
            row["revision"] == diag["revision"] == excluded["revision"] and diag["complete"] and
            [r["arm"] for r in diag["rows"]] == ["stock", "stock", "off", "stock", "stock", "off", "stock", "stock"]
            and row["arm"] == base.plan.schedule(index, 0, ARMS)[0][0] and row["block"] == 0 and
            row["outcome"] == "difference" and row["ns"] > 0 and row["passes"] == len(row["passes_detail"]) and
            row["differences"] == excluded["differences"] == ["recorded external inputs"],
            "Discarded cold failure or original-only retries")
    # This diagnostic is deliberately ineligible. Do not turn either of
    # the two stock inventories into a new timing oracle.
    records = diag["rows"]
    originals = {r["proof"] for r in records if r["arm"] == "stock"}
    require(len(originals) == 2 and len({r["pdf"] for r in records}) == 1 and
            all(r["proof"] in originals and r["order"] and r["generated"] for r in records),
            "Lost stock variability")
    first = records[0]["generated"]
    for r in records:
        changed = {k for k in r["generated"].keys() | first.keys() if r["generated"].get(k) != first.get(k)}
        require(changed == r["changed"].keys() and bool(changed) == (r["proof"] != records[0]["proof"]),
                "Lost cache difference")
    require(len(data["repeats"]) == len(AGAIN) and {g["id"] for g in data["repeats"]} == AGAIN and
            {g["id"] for g in data["cold"]} == EMPTY-{key} and len(by_id) == 32 and
            {g["id"] for g in data["warm"] if g["group"] == "independent"} == INDEPENDENT,
            "Incomplete selection")
    for group in data["repeats"]:
        first = by_id[group["id"]]
        require(not group["failed"] and all(group[k] == first[k] for k in
                ("index", "group", "edits", "audit", "activity")) and
                group["rounds_ns"] != first["rounds_ns"], "Unmatched repetition")
        base.check_group(group, ARMS, False, stateless=STATELESS)
    for group in data["warm"] + data["repeats"]:
        check_activity(group)
    for group in data["warm"] + data["cold"] + data["repeats"]:
        for block in group["blocks"]:
            for arm, (_, stop) in zip(ARMS, block["costs"]):
                require(arm not in STATELESS or stop == 0, "Teardown on a stateless arm")
        steps = [step for block in group["blocks"] for step in block["steps"]]
        check_receipts(group, by_id[group["id"]], steps)
        rows = [row for step in steps for row in step]
        require(len(group["rounds_ns"]) == len(rows), "Missing pass times")
        for row, times in zip(rows, group["rounds_ns"]):
            arm, _, ns, passes, _, state, guard, repeat, publish, paths, _ = row
            require(all(type(t) is int and t > 0 for t in times) and
                    len(times) == len(paths) and repeat == sum(times[1:]), "Changed pass budget")
            if not group["failed"]:
                require(len(times) == passes and guard <= sum(times) <= ns-publish, "Impossible total")
                if arm in STATELESS:
                    require(not state and not guard and all(path == "F" for path in paths),
                            "Unowned state on full build")

def selection(data, earlier):
    validate(data)
    require(len(earlier["warm"]) == 29 and data["builds"]["frames"] == earlier["builds"]["engine"]
            and data["builds"]["legacy"] == earlier["builds"]["legacy"], "Changed prior sample or control")
    for a, b in zip(data["warm"], earlier["warm"]):
        require(all(a[k] == b[k] for k in ("index", "id", "edits", "group", "failed")) and
                [row[:3] for row in a["audit"]] == [row[:3] for row in b["audit"]],
                "Changed prior history or rejection")


def coverage(groups, arm):
    first = [r for g in groups for r in base.visits(g, arm, [0])]
    edits = [r for g in groups for r in base.visits(g, arm, [1, 2, 3])]
    rows = first+edits
    costs = [b["costs"][ARMS.index(arm)] for g in groups for b in g["blocks"]]
    def ms(values):
        return round(median(values)/1e6, 4)
    return dict(deliveries=Counter(r[1] for r in rows), initial=Counter(p for r in first for p in r[9]),
                edit_path=Counter(r[9][0] for r in edits), paths=Counter(p for r in rows for p in r[9]),
                open_ms=ms(c[0] for c in costs), close_ms=ms(c[1] for c in costs),
                publish_ms=ms(r[8] for r in rows), guard_ms=ms(r[6] for r in edits),
                repeat_ms=ms(r[7] for r in first), rss_kib=max(r[4] for r in rows),
                retained_bytes=max(r[5] for r in rows))


def compare(groups, phases, baseline="stock", targets=ARMS, *, cold=False, arms=ARMS):
    """Use only the requested contrasts but keep setup and final teardown."""
    rows = []
    for group in groups:
        for arm in dict.fromkeys((baseline, *targets)):
            pos = arms.index(arm)
            for number, block in enumerate(group["blocks"]):
                chosen = [next(row for row in block["steps"][i] if row[0] == arm) for i in phases]
                start, stop = block["costs"][pos]
                total = sum(r[2] for r in chosen)
                total += start if 0 in phases else 0
                total += stop if cold or 3 in phases else 0
                rows.append(dict(key=group["id"], arm=arm, block=number, outcome="ok",
                                 ns=total if len(phases) == 4 else total/len(phases),
                                 rss=max(r[4] for r in chosen), state=max(r[5] for r in chosen),
                                 passes=sum(r[3] for r in chosen)))
    results = {}
    for arm in targets:
        if arm == baseline:
            continue
        c = base.stats.compare(rows, arm, baseline)
        require(c and c["n"] == len(groups), "Missing observation")
        c["change"] = -c["percent"]
        c["change_ci"] = [-v for v in c["ci_percent"][::-1]] if c["ci_percent"] else None
        c["ratio_of_means_change"] = round(100*(c["ms"][0]/c["ref_ms"][0]-1), 4)
        results[arm] = c
    return results


def process_cost(groups, phases):
    """Pass budgets separately from complete deliveries. No inherited C counters."""
    rows = []
    for group in groups:
        times = iter(group["rounds_ns"])
        for block, session in enumerate(group["blocks"]):
            for phase, step in enumerate(session["steps"]):
                for r in step:
                    elapsed = next(times)
                    if phase in phases:
                        rows.append(dict(key=group["id"], block=block, arm=r[0], phase=phase,
                                         passes=r[3], ns=sum(elapsed), rss=r[4], state=r[5]))
    merged = {}
    for row in rows:
        key = row["key"], row["arm"], row["block"]
        current = merged.setdefault(key, dict(row, ns=0, passes=0, outcome="ok"))
        current["ns"] += row["ns"]/len(phases)
        current["passes"] += row["passes"]
        current["rss"] = max(current["rss"], row["rss"])
        current["state"] = max(current["state"], row["state"])
    return {arm: base.stats.compare(merged.values(), arm) for arm in ARMS if arm != "stock"}


def summarize(data):
    validate(data)
    groups = [g for g in data["warm"] if not g["failed"]]
    failed = {g["id"]: g["failed"] for g in data["warm"] if g["failed"]}
    require(len(groups) == 26 and len(failed) == 6, "Unexpected reference failures")
    result = dict(failed=failed, coverage={a: coverage(groups, a) for a in ARMS})
    result["audit"] = dict(revisions=sum(len(g["audit"]) for g in groups),
                           compiled=sum(bool(a) for g in groups for a in g["activity"]),
                           paths=Counter(p[0] for g in groups for r in g["audit"] for p in r[5]))
    phases = base.PHASES | {"third": [3]}
    result["stock"] = {k: compare(groups, v) for k, v in phases.items()}
    result["process"] = {k: process_cost(groups, phases[k]) for k in ("first", "sustained")}
    result["cold"] = compare(data["cold"], [0], cold=True)
    for arm, targets in (("erased", ("off",)), ("Z", ("KZ",)), ("off", ("K", "Z", "KZ")),
                         ("newAB", ("ABK", "ABKZ")),
                         ("AB", ("ABFSD", "newAB", "ABK", "ABKZ")), ("ABK", ("ABKZ",))):
        result[arm] = {k: compare(groups, v, arm, targets) for k, v in phases.items()}
    for name, ids in (("tail", {"logbook", "long", "field"}),
                      ("independent", INDEPENDENT), ("first_pair", AGAIN), ("repeat", AGAIN)):
        selected = data["repeats"] if name == "repeat" else [g for g in groups if g["id"] in ids]
        result[name] = {k: compare(selected, phases[k]) for k in ("first", "edit", "sustained", "session")}
        result[name]["direct"] = compare(selected, phases["sustained"], "newAB", ("ABK", "ABKZ"))
    return result


def save(data, stream):
    """Keep one ordered delivery per line, including for the fresh repetition."""
    def packed(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    tables = ("warm", "cold", "repeats")
    stream.write(packed({k: v for k, v in data.items() if k not in tables})[:-1])
    for table in tables:
        stream.write(',\n"'+table+'":[\n')
        for i, group in enumerate(data[table]):
            if i:
                stream.write(',\n')
            stream.write(packed({k: v for k, v in group.items() if k != "blocks"})[:-1]+',\n"blocks":[')
            for n, block in enumerate(group["blocks"]):
                if n:
                    stream.write(',\n')
                stream.write('{"costs":'+packed(block["costs"])+',"steps":[\n')
                stream.write(',\n'.join('[\n'+',\n'.join(map(packed, step))+'\n]' for step in block["steps"]))
                stream.write(']}')
            stream.write(']}')
        stream.write('\n]')
    stream.write('}\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--read", type=Path)
    inputs.add_argument("--measurements", nargs="+", type=Path)
    parser.add_argument("--proof", nargs="+", type=Path)
    parser.add_argument("--repeat", nargs="+", type=Path)
    parser.add_argument("--stopped", type=Path)
    parser.add_argument("--diagnosis", type=Path)
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    if args.read:
        data = base.load(args.read)
    else:
        require(args.proof and args.repeat and args.stopped and args.diagnosis, "Missing audit or repetition")
        data = export(map(base.load, args.measurements), map(base.load, args.proof),
                      map(base.load, args.repeat), base.load(args.stopped), base.load(args.diagnosis))
    selection(data, base.load(Path(__file__).resolve().parents[1]/"benchmarks/general/frames.json"))
    summary = summarize(data)
    if args.save:
        with args.save.open("x", encoding="utf-8", newline="\n") as stream:
            save(data, stream)
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
