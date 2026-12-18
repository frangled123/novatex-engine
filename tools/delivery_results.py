#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Validate raw per-pass evidence before exporting a portable, path-free record."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median

if __package__:
    from . import delivery_plan as plan, v2_results as stats
else:
    import delivery_plan as plan
    import v2_results as stats

require = plan.require
FIELDS = ("arm", "outcome", "ns", "passes", "rss_kib", "state_bytes", "guard_ns", "repeat_ns",
          "publish_ns", "paths", "evidence")
PATHS = {"body": "B", "initial": "I", "full": "F"}
PHASES = {"first": [0], "edit": [1], "next": [2, 3], "sustained": [1, 2, 3], "session": [0, 1, 2, 3]}
STATELESS = ("off", "stock", "C", "oldC")


def audit(item):
    require(item["completed"] and item["rows"], "Missing audit")
    groups = [[r for r in item["rows"] if r["arm"] == role] for role in ("clean", "stock", "checkpoint")]
    require(len(set(map(len, groups))) == 1 and len(item["rows"]) == 3*len(groups[0]), "Lost control")
    rows = []
    for clean, stock, row in zip(*groups):
        require(clean["revision"] == stock["revision"] == row["revision"] and
                clean["edit"] == stock["edit"] == row["edit"], "Different audited input")
        if "unsupported" in item:
            require(len(groups[0]) == 1 and
                    clean["outcome"] == stock["outcome"] == row["outcome"] == item["unsupported"],
                    "Lost failure")
            return [[row["edit"], row["revision"], item["unsupported"]]]
        require(row["passes"] == stock["passes"] == len(row["samples"]) and
                clean["pages"] == stock["pages"] == row["pages"] and
                row["evidence"] == stock["evidence"] and row["bytes"] in ("identical", "xref-id-only") and
                (row["pdf"] == stock["pdf"]) == (row["bytes"] == "identical"), "Lost delivery")
        rounds = []
        for s in row["samples"]:
            point, depth = s.get("boundary"), s["resume"]
            require(bool(point) == bool(depth), "Invented reuse")
            mode = ("I" if point.get("initial") else "B") if depth else s.get("reason", "F")
            execution = s.get("execution", [])
            if depth:
                require(not s.get("reason") and execution[1:3] == [point["lines"], point["pages"]] and
                        execution[3] > 0 and (execution[0] > 0 if mode == "B" else
                        depth == 1 and s["changed_byte"] is None and not any(execution[1:3])),
                        "Unverified boundary")
            elif execution:
                require(not any(execution[:3]), "Claimed skipped work in a full pass")
            rounds.append([mode, depth, s.get("invalidated", 0), len(s.get("saved", [])),
                           point["pos"] if point else 0, execution, s.get("retired") or s.get("refusal")])
        rows.append([row["edit"], row["revision"], row["pages"], row["pdf"], row["evidence"], rounds])
    return rows


def revisions(group, checks, cold):
    refs, edits = group["references"], group["edits"]
    if group["failed"]:
        require(not cold and not refs and len(checks) == len(edits) == 1 and
                checks[0][0] == edits[0] and checks[0][2:] == [group["failed"]], "Lost rejection")
        return
    count = 1 if cold else 4
    # Same selection as delivery_corpus.versions, including the initial seed.
    selected = [r for r in checks if r[0] not in ("unchanged", "undo", "redo")][:count]
    require(len(selected) == len(refs) == len(edits) == count and
            len({r[0] for r in refs}) == count, "Missing or duplicate revision")
    for edit, ref, audited in zip(edits, refs, selected):
        require(len(ref) == (2 if cold else 5) and ref[1] > 0 and
                [edit, *ref[:2]] == audited[:3], "Unmatched edit, input or page count")
    if not cold:
        require(all(r[2] > 0 and r[3] for r in refs) and len({r[3] for r in refs}) == count,
                "Missing or invisible edit")


def compact(group, checks, cold, *, arms=None, stateless=STATELESS):
    require(group["completed"] and group["rows"] and bool(group.get("cold")) == cold, "Incomplete group")
    failed = group.get("reference_failure")
    if arms is None:
        arms = plan.COLD if cold else plan.ARMS
    stages = 1 if cold or failed else 4
    refs = group.get("references", [])
    result = dict(id=group["id"], group=group["group"], index=group["index"], edits=list(group["edits"][:stages]),
                  references=refs, failed=failed, blocks=[])
    revisions(result, checks, cold)
    if not cold:
        result["audit"] = checks
    offset = 0
    for number in range(1 if failed else 2):
        times = group["overhead"][str(number)]
        require(times.keys() == set(arms), "Missing session")
        costs = [[times[a]["open"], times[a]["close"]] for a in arms]
        require(all(x >= 0 for pair in costs for x in pair), "Invalid overhead")
        require(all(times[a]["close"] > 0 for a in arms if a not in stateless),
                "Unaccounted disposal")
        block = dict(costs=costs, steps=[])
        result["blocks"].append(block)
        disabled = set()
        for i, order in enumerate(plan.schedule(group["index"], number, arms)[:stages]):
            expected = [a for a in order if a not in disabled]
            actual = group["rows"][offset:offset+len(expected)]
            offset += len(expected)
            require([r["arm"] for r in actual] == expected and all(
                r["phase"] == plan.PHASES[i] and r["block"] == number and r["key"] == group["id"]
                for r in actual), "Changed order")
            require(actual[0]["revision"] == (checks[0][1] if failed else refs[i][0]), "Different revision")
            plan.verified(actual, bool(failed))
            if not failed:
                stock = next(r for r in actual if r["arm"] == "stock")
                require(stock["pages"] == refs[i][1] and (cold or stock["visual"] == refs[i][3]),
                        "Different reference output")
            step = []
            for r in actual:
                outcome = r["outcome"]
                if outcome not in ("ok", *plan.UNVERIFIED):
                    disabled.add(r["arm"])
                if outcome == "ok":
                    outcome = "=" if r["bytes"] == "identical" else "id"
                paths = [why or PATHS[mode] for _, mode, why in r["passes_detail"]]
                step.append([r["arm"], outcome, r["ns"], r.get("passes", 0), r["rss"], r["state"],
                             r["guard_ns"], r["repeat_ns"], r.get("publish_ns"), paths,
                             r.get("evidence", "")[:16]])
            block["steps"].append(step)
    require(offset == len(group["rows"]), "Unpaired samples")
    return result


def rejected_cold(report, identity, checked):
    """Keep the failed prefix for review. It never enters paired statistics."""
    require(not report["finished"] and report["cold"] and len(report["groups"]) == 1 and
            all(report[k] == v for k, v in identity.items() if k != "isolated"),
            "Unexpected incomplete report")
    group, = report["groups"]
    rows = group["rows"]
    key = group["id"]
    revision = checked[key][0][1]
    order = [(b, a) for b in (0, 1) for a in plan.schedule(group["index"], b, plan.COLD)[0]]
    require(not group["completed"] and rows and [(r["block"], r["arm"]) for r in rows] == order[:len(rows)]
            and all(r["revision"] == revision and r["ns"] > 0 for r in rows)
            and all(r["outcome"] == "ok" for r in rows[:-1]) and rows[-1]["outcome"] == "difference"
            and rows[-1]["differences"], "Missing failed delivery evidence")
    return dict(id=key, revision=revision, differences=rows[-1]["differences"],
                attempts=[[r["block"], r["arm"], r["outcome"], r["ns"], r["passes"], r["bytes"],
                           r["visual"], r.get("evidence")] for r in rows])


def export(reports, proofs, rejected=()):
    identity = None
    result = dict(fields=list(FIELDS), warm=[], cold=[], arms=list(plan.ARMS), cold_arms=list(plan.COLD))
    builds = {}
    checked = {}
    for proof in proofs:
        require(proof["complete"] and proof["build"]["audit"], "Incomplete or ordinary audit")
        require(not checked.keys() & proof["results"].keys(), "Duplicate proof")
        checked.update({key: audit(item) for key, item in proof["results"].items()})
        require(builds.setdefault("audit", proof["build"]) == proof["build"], "Changed audit build")
    for report in reports:
        require(report["finished"] and report.get("isolated") and not report["engine"]["audit"] and
                not report["legacy"]["audit"], "Partial, shared or instrumented timing")
        actual = {k: report[k] for k in ("arch", "external", "isolated", "format", "trees", "engine", "legacy")}
        if identity is None:
            identity = actual
        require(identity == actual, "Unmatched timing builds")
        dest = result["cold" if report["cold"] else "warm"]
        for group in report["groups"]:
            dest.append(compact(group, checked[group["id"]], report["cold"]))
    require(checked.keys() == {g["id"] for g in result["warm"]}, "Missing timed project")
    result["excluded"] = [rejected_cold(report, identity, checked) for report in rejected]
    result.update(builds=dict(identity, **builds))
    for key in ("warm", "cold"):
        groups = result[key]
        groups.sort(key=lambda g: g["index"])
    validate(result)
    return result


def check_group(group, arms, cold, *, stateless=STATELESS):
    failed = bool(group["failed"])
    require(len(group["blocks"]) == (1 if failed else 2), "Missing reversal")
    if not cold:
        revisions(group, group["audit"], False)
    for n, block in enumerate(group["blocks"]):
        require(len(block["steps"]) == (1 if cold or failed else 4) and
                len(block["costs"]) == len(arms), "Incomplete report")
        for arm, (start, stop) in zip(arms, block["costs"]):
            require(start >= 0 and stop >= 0 and (stop or arm in stateless),
                    "Unaccounted setup or disposal")
        disabled = set()
        for i, step in enumerate(block["steps"]):
            order = plan.schedule(group["index"], n, arms)[i]
            require([r[0] for r in step] == [a for a in order if a not in disabled], "Unbalanced order")
            stock, = [r for r in step if r[0] == "stock"]
            for row in step:
                arm, outcome, ns, passes, rss, state, guard, repeat, publish, paths, evidence = row
                require(ns > 0, "Timing gap")
                if outcome not in ("=", "id", *plan.UNVERIFIED):
                    disabled.add(arm)
                if arm in plan.EXTERNAL:
                    if outcome in ("=", "id"):
                        require(not failed and passes == stock[3] == 1 and len(evidence) == 16 and rss > 0,
                                "Incomplete external evidence")
                    continue
                if failed:
                    require(outcome == group["failed"], "Lost rejection")
                    continue
                require(outcome in ("=", "id") and len(evidence) == 16 and stock[-1] == evidence and
                        stock[3] == passes == len(paths) > 0 and rss > 0 and state >= 0 and
                        0 <= guard <= ns and 0 <= repeat <= ns and 0 <= publish <= ns,
                        "Invalid native sample")
                plan.native_cost(arm, i == 0, paths, ns, guard, repeat, publish)


def visits(group, arm, phases):
    for block in group["blocks"]:
        for phase in phases:
            for row in block["steps"][phase]:
                if row[0] == arm and row[1] in ("=", "id"):
                    yield row


def comparison(groups, arms, phases, cold=False, baseline="stock"):
    rows = []
    for group in groups:
        for pos, arm in enumerate(arms):
            if len(list(visits(group, arm, phases))) != 2*len(phases):
                continue
            for number, block in enumerate(group["blocks"]):
                selected = [next(r for r in block["steps"][i] if r[0] == arm) for i in phases]
                begin, end = block["costs"][pos]
                total = sum(r[2] for r in selected)
                total += begin if 0 in phases else 0
                total += end if cold or 3 in phases else 0
                rows.append(dict(key=group["id"], arm=arm, block=number, outcome="ok",
                                 ns=total if len(phases) == 4 else total/len(phases),
                                 rss=max(r[4] for r in selected), state=max(r[5] for r in selected),
                                 passes=sum(r[3] for r in selected)))
    return {a: stats.compare(rows, a, baseline) for a in arms if a != baseline}


def validate(data, *, arms=plan.ARMS, cold_arms=plan.COLD, stateless=STATELESS):
    require(list(FIELDS) == data["fields"] and list(arms) == data["arms"] and
            list(cold_arms) == data["cold_arms"], "Unknown schema")
    b = data["builds"]
    engine, legacy, proof = b["engine"], b["legacy"], b["audit"]
    prior = legacy["inputs"]["files"]
    digests = [engine["inputs"]["reference"], b["format"], engine["ledger"],
               engine["binary"], legacy["binary"], proof["binary"], *engine["inputs"]["files"].values()]
    require(b["isolated"] is True and engine["audit"] is legacy["audit"] is False and
            all(isinstance(h, str) and len(h) == 64 and not set(h)-set("0123456789abcdef") for h in digests) and
            prior and prior.items() <= engine["inputs"]["files"].items() and
            proof["audit"] is True and engine["inputs"] == proof["inputs"] and
            engine["inputs"]["reference"] == legacy["inputs"]["reference"] and
            engine["inputs"]["format"] == legacy["inputs"]["format"] == b["format"] and
            engine["ledger"] == legacy["ledger"] == proof["ledger"] and
            len({engine["binary"], proof["binary"], legacy["binary"], engine["inputs"]["reference"]}) == 4,
            "Unmatched or instrumented builds")
    warm = {g["id"]: g for g in data["warm"] if not g["failed"]}
    seen = set()
    for group in data["excluded"]:
        key = group["id"]
        require(key in warm and key not in seen and group["revision"] == warm[key]["references"][0][0]
                and group["differences"], "Invalid exclusion")
        seen.add(key)
    for key, sequence in (("cold", cold_arms), ("warm", arms)):
        groups = data[key]
        require(len(groups) == len({g["id"] for g in groups}) == len({g["index"] for g in groups}),
                "Duplicate project")
        for group in groups:
            if key == "cold":
                src = warm.get(group["id"])
                require(src and group["id"] not in seen and src["index"] == group["index"] and
                        src["group"] == group["group"], "Unmatched or excluded cold project")
                revisions(group, src["audit"], True)
            check_group(group, sequence, key == "cold", stateless=stateless)


def summarize(data):
    validate(data)
    accepted = [g for g in data["warm"] if not g["failed"]]
    prior = [g for g in accepted if g["group"] not in ("nested", "new")]
    common = [g for g in accepted if all(len(list(visits(g, arm, range(4)))) == 8 for arm in plan.ARMS)]
    restored = [g for g in accepted if all(sum(r[9][0] == "B" for r in visits(g, arm, (1, 2, 3))) == 6
                                           for arm in ("oldA", "oldAC", "ABC"))]
    result = {name: comparison(accepted, plan.ARMS, phases) for name, phases in PHASES.items()}
    for name, groups in (("prior", prior), ("common", common), ("restored", restored)):
        result[name] = dict(ids=[g["id"] for g in groups],
                            sustained=comparison(groups, plan.ARMS, PHASES["sustained"]))
    result["cold"] = comparison(data["cold"], plan.COLD, [0], True)
    excluded = {g["id"]: g["differences"] for g in data["excluded"]}
    result["excluded_cold"] = excluded
    result["failed"] = {g["id"]: g["failed"] for g in data["warm"] if g["failed"]}
    result["coverage"] = {}
    for arm in plan.ARMS:
        first = [r for g in accepted for r in visits(g, arm, [0])]
        edits = [r for g in accepted for r in visits(g, arm, [1, 2, 3])]
        stages = [r for g in accepted for b in g["blocks"] for step in b["steps"] for r in step if r[0] == arm]
        cost = [b["costs"][plan.ARMS.index(arm)] for g in accepted for b in g["blocks"]]
        result["coverage"][arm] = dict(
            attempted=Counter(r[1] for r in stages), edits=len(edits),
            edit_path=Counter(r[9][0] for r in edits), initial=Counter(p for r in first for p in r[9]),
            open_ms=median(c[0] for c in cost)/1e6, close_ms=median(c[1] for c in cost)/1e6,
            guard_ms=median(r[6] for r in edits)/1e6 if edits else None,
            repeat_ms=median(r[7] for r in first)/1e6 if first else None)
    return result


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(data, stream):
    """One compact line per delivery, including all ordered passes."""
    def packed(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    header = {k: v for k, v in data.items() if k not in ("cold", "warm")}
    stream.write(packed(header)[:-1])
    for kind in ("warm", "cold"):
        stream.write(',\n"'+kind+'":[\n')
        for i, group in enumerate(data[kind]):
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
    parser.add_argument("--proof", type=Path, nargs="+")
    parser.add_argument("--rejected-cold", type=Path, action="append", default=[])
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    if args.measurements and not args.proof:
        parser.error("Export needs an independent audit via --proof")
    data = load(args.read) if args.read else export(
        map(load, args.measurements), map(load, args.proof), map(load, args.rejected_cold))
    summary = summarize(data)
    if args.save:
        with args.save.open("x", encoding="utf-8") as stream:
            save(data, stream)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
