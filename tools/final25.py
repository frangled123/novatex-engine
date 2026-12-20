#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Reconcile final engine receipts and paired delivery shards against the frozen populations."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

if __package__:
    from . import guard_results, measure25 as bench, results25 as results
else:
    import guard_results
    import measure25 as bench
    import results25 as results

check, need, study = results.prior, results.need, results.study
proof = check.proof
DATA = study.source.DATA
BULK = "d2ac8d4b4dccb7b482f23803e4371f77121d121fc9ab47fc8f48f11b5c5a240f"
FROZEN = {
    "audit": "2ea93bf6deb114ad1b6419cf04cb15ba2b4ecc21432d89ff173ab6af611a8391",
    "empty": "778f70d6ae43598f4bae20b8d34ccf514feddf609b84f3b19b23a0862070fddd",
    "held": "a2410bcfdbade8595760b59062282c56f118a1ad1d6bb5f800b84df05ab52305",
    "main": "8af6924450ea5109b2d6e5614a08335d3711dab512831a8c69335e9c26723b3b",
    "repeat": "55f6cae32eeb54180c0c57d018979ca9088047c46f3e6a5709fe5fc35b519b7c",
}


def stable(receipt):
    # Paths of private workspaces enter the input digests.  Compare those
    # inside a run. Bind the stable parts to the earlier independent stock run.
    return [receipt[1], len(receipt[2]), *receipt[4:]]


def registration():
    _, old = study.inputs()
    held = bench.audit.holdouts25.registration()
    subjects = {}
    for key, c in old.items():
        controls = [[stable(clean), stable(stock)] for _, clean, stock in c["controls"]]
        subjects[key] = (c["index"], c["group"], c["failed"], [s[:3] for s in c["audit"]], controls)
    for key, rows in held["qualified"].items():
        revs = [["first" if not i else f"revision-{i}", row[3], row[0]] for i, row in enumerate(rows)]
        subjects[key] = (len(subjects), "holdout25", None, revs, rows)
    engine = study.source.read(DATA/"bulk25.json", BULK)
    return subjects, engine


class Hint:
    def __init__(self):
        self.cause = None
        self.extended = False

    def step(self, extension, selection, choice, cause, denial, stop):
        second, renew, ns = extension
        need(type(second) is type(renew) is bool and second == self.extended and
             proof.natural(ns) and ns <= selection and bool(ns) == (choice == "full" and not second)
             and (not renew or ns > 0) and (not second or choice in ("recheck", "full", "refused")),
             "Bad renewal or clock")
        if choice == "full":
            need(self.cause and self.cause == cause and not denial and not stop, "Invented negative evidence")
        self.cause = cause if renew else (denial if stop else None)
        self.extended = renew


def reduce_case(raw):
    case = check.decisions(raw)
    case["raw"] = proof.digest(raw)
    if not case["failed"]:
        n = len(case["audit"])
        triples = []
        for i, (step, seq) in enumerate(zip(case["audit"], case["launches"])):
            rows = [raw["rows"][i+j*n] for j in range(3)]
            triples.append(step[:2]+[s["pdf"] for s in rows])
            need(len(rows[2]["samples"]) == len(seq), "Missing kernel execution")
            for s, original in zip(seq, rows[2]["samples"]):
                s["extension"] = original["extension"]
                s["candidate"] = original["candidate"]
        case["pdf_binding"] = check.pdf_binding(case, triples)
    return case


def validate_case(key, c, spec, *, window=None):
    index, kind, failed, revisions, registered = spec
    need(c["index"] == index and c["group"] == kind and c["failed"] == failed and
         [a[:3] for a in c["audit"]] == revisions and proof.sha(c["raw"]), "Different project "+key)
    if failed:
        check.validate_case(c, frozen=False)
        need("pdf_binding" not in c, "False acceptance")
        return
    need(len(c["controls"]) == len(c["launches"]) == len(c["audit"]) == len(registered)
         and proof.natural(c["reap"]),
         "Lost history")
    triples = [a[:2]+[x[0], a[3], a[3]] for a, x in zip(c["audit"], c["controls"])]
    need(check.pdf_binding(c, triples) == c["pdf_binding"], "PDF history mismatch")
    stack, hint = [], Hint()
    for i, (row, steps, (pdf, clean, stock)) in enumerate(zip(c["audit"], c["launches"], c["controls"])):
        _, revision, pages, delivered, tag, rounds = row
        need(all(map(proof.sha, (pdf, revision, delivered))) and len(steps) == len(rounds) > 0 and
             clean[6] == stock[6] and stock[0] == tag, "Bad control receipt")
        proof.check_receipt(clean, len(clean[2]), stock[4], pages)
        proof.check_receipt(stock, len(steps), stock[4], pages)
        prior = ([pages, len(clean[2]), clean[4], revision] if kind in ("holdout25", "independent29")
                 else [stable(clean), stable(stock)])
        need(prior == registered[i], "Original control changed")
        for j, (p, s) in enumerate(zip(rounds, steps)):
            path, denied, live = p[0], p[6], p[0] in ("I", "B")
            clock = s.get("validation")
            work = guard_results.observer_work(clock, window=window)
            check.budget(path, s.get("ns"), s.get("guard"), s.get("select_ns"), work, clock["reap_ns"], denied)
            # Each retained file can be compared once before and once after execution.
            # Retirement drops the buffered bytes before the sample is exported.
            memory = clock["retained_bytes"]
            active = path in ("B", "I", "F") and not denied
            limit = memory if active else check.audit.adaptive24.dep.LIMIT
            need((not memory or active) and clock["compared_bytes"] <= 2*limit, "Impossible validation counters")
            enabled = check.policy(path, s["choice"], s["cause"], denied, s["stop"], s["select_ns"],
                                   False, hint.cause)
            hint.step(s["extension"], s["select_ns"], s["choice"], s["cause"], denied, s["stop"])
            need(s["candidate"] is enabled and s.get("retired") == denied and s["order"] == stock[2][j]
                 and s["layout"] == (("inherited" if live else "fresh") if enabled else "off")
                 and ("init" in s) == (enabled and not live) and ("dispatch" in s) == enabled
                 and proof.natural(s["rss"]) and s["rss"] > 0, "Unmatched engine path")
            if enabled:
                need(s["dispatch"] == [21, 1018752], "Wrong sparse workload")
                if not live:
                    fmt, tables = s["init"]
                    need(fmt[:2] == [15385854, 217195] and len(fmt) == 4 and
                         all(proof.natural(x) and x for x in fmt) and max(fmt[2:]) <= s["ns"]
                         and tables == s["dispatch"],
                         "Incomplete native load")
            events = s.get("events")
            running = path in ("B", "I", "F", "no-boundary") or bool(denied)
            proof.check_execution(p, [events[k] for k in proof.EVENTS] if events else None, stack,
                                  pages, i == 0, j == len(steps)-1, running)


def gather(paths):
    subjects, engine = registration()
    cases = {}
    identity = dict(binary=engine["binary"], **{k: check.frozen_record()[k] for k in ("trees", "format")})
    for path in paths:
        shard = check.read(path)
        need(shard["complete"] is True and shard["cases"] and proof.natural(shard["shard"]) and
             proof.natural(shard["count"]) and shard["shard"] < shard["count"] and
             all(shard[k] == v for k, v in identity.items()), "Foreign audit shard")
        for key, raw in shard["cases"].items():
            need(key in subjects and key not in cases and
                 raw["index"] % shard["count"] == shard["shard"], "Unexpected or duplicate project")
            cases[key] = reduce_case(raw)
    need(cases.keys() == subjects.keys(), "Incomplete corpus")
    return dict(identity, cases={k: cases[k] for k in subjects})


def validate(report, *, window=None):
    subjects, engine = registration()
    need(report["binary"] == engine["binary"] and list(report["cases"]) == list(subjects) and
         len({c["raw"] for c in report["cases"].values()}) == len(subjects) and
         all(report[k] == check.frozen_record()[k] for k in ("trees", "format")), "Lost cohort or mixed engines")
    for k, c in report["cases"].items():
        validate_case(k, c, subjects[k], window=window)


def tallies(cases):
    out = Counter()
    for c in cases:
        if c["failed"]:
            out["rejected"] += 1
            continue
        out["accepted"] += 1
        body = False
        for i, (r, steps, controls) in enumerate(zip(c["audit"], c["launches"], c["controls"])):
            out["revisions"] += 1
            out["pages"] += r[2]
            out["identical_clean"] += r[3] == controls[0]
            if i:
                out["edits"] += 1
                out["body_edits"] += r[5][0][0] == "B"
            for p, s in zip(r[5], steps):
                out["passes"] += 1
                out[s["layout"]] += 1
                out[s["choice"]] += 1
                out["renewed"] += s["extension"][1]
                out["retired"] += bool(p[6])
                out["body"] += p[0] == "B"
                out["initial"] += p[0] == "I"
                body |= p[0] == "B"
        out["body_projects"] += int(body)
    return dict(out)


def header(series, engine):
    controls = check.frozen_record()
    identities = dict(controls["builds"], bulk=engine["ordinary"]["binary"],
                      bulk_recipe="e2f5191b2fd88f7f044f11da4a990d8be16bea0f4e261bb8c596922993b2d75f")
    return dict(builds=identities, arms=bench.schedule(series), series=series, cold=series == "empty",
                repeat=series == "repeat", host=controls["host"], plan=study.PLAN,
                format=controls["format"], trees=controls["trees"])


def pack(raw, case, expected, direct=bench.DIRECT):
    need(raw["complete"] is True and all(raw[k] == v for k, v in expected.items()), "Wrong execution identity")
    group, = raw["groups"]
    arms = expected["arms"]
    item = check.old.compact(group, case["audit"], expected["cold"], arms=arms, stateless=direct)
    item.pop("audit", None)
    rows = group["rows"]
    if expected.get("account_wall"):
        item["request_ns"] = [r["request_ns"] for r in rows]
    item.update(raw=proof.digest(raw), receipts=[proof.receipt(r) for r in rows if r["arm"] == "stock"],
                rounds=[[[s[0] for s in r["passes_detail"]], r["dispatch"], r["published"]] for r in rows],
                usage=[r["usage"] for r in rows if r["arm"] in direct],
                pdf_manifest=proof.digest([[r["revision"], r["arm"], r["pdf_sha256"]] for r in rows]))
    return item


def validate_group(g, case, info, stateless=bench.DIRECT, policies=bench.POLICY):
    arms, cold = info["arms"], info["cold"]
    need(len(policies) % 2 == 0 and len(set(policies)) == len(policies), "Expected fixed/adaptive pairs")
    n = 1 if cold else 4
    count = n*2*len(arms)
    need(g["group"] == case["group"] and g["index"] == case["index"]+int(info["repeat"]) and
         not case["failed"] and g["failed"] is None and len(g["blocks"]) == 2 and
         len(g["receipts"]) == n*2 and g["receipts"][:n] == g["receipts"][n:] and
         len(g["rounds"]) == count and proof.sha(g["raw"]), "Wrong series or block")
    check.old.revisions(g, case["audit"], cold)
    if info.get("account_wall"):
        walls = g.get("request_ns", [])
        flat = [row for block in g["blocks"] for step in block["steps"] for row in step]
        need(len(walls) == len(flat) == count and all(type(t) is int and t >= r[2]
             for t, r in zip(walls, flat)), "Missing request time or shorter than delivery")
    receipts = iter(g["receipts"])
    process = iter(g["rounds"])
    direct, manifest = [], []
    controls = [c[2] for a, c in zip(case["audit"], case["controls"])
                if a[0] not in ("unchanged", "undo", "redo")]
    for b, block in enumerate(g["blocks"]):
        hints, old, live = {name: Hint() for name in policies}, None, set()
        need(len(block["costs"]) == len(arms) and len(block["steps"]) == n, "Missing session")
        for arm, (opened, closed) in zip(arms, block["costs"]):
            need(proof.natural(opened) and opened > 0 and proof.natural(closed) and
                 (closed == 0 if arm in stateless else closed > 0), "Missing disposal")
        for i, rows in enumerate(block["steps"]):
            order = check.old.plan.schedule(g["index"], b, arms)[i]
            need([r[0] for r in rows] == order, "Wrong schedule")
            ref, control, receipt = g["references"][i], controls[i], next(receipts)
            proof.check_receipt(receipt, len(control[2]), control[4], ref[1])
            need(receipt[1] == control[1] and receipt[4:] == control[4:] and proof.sha(ref[0]) and
                 (cold or (receipt[4] == ref[3] and proof.sha(ref[4]) and proof.natural(ref[2]))),
                 "Changed original receipt")
            for row in rows:
                arm, outcome, ns, passes, rss, retained, guard, rerun, publish, paths, tag = row
                timers, calls, pdf = next(process)
                need(outcome in ("=", "id") and proof.sha(pdf) and
                     (cold or (outcome == "=") == (pdf == ref[4])) and len(calls) == passes == len(receipt[2])
                     and tag == receipt[0][:16], "Missing PDF or pass")
                proof.check_passes(arm, i == 0, timers, passes, paths, ns, rss, retained, guard, rerun, publish)
                manifest.append([ref[0], arm, pdf])
                if arm in stateless:
                    direct.append([timers, calls, pdf])
                spent = 0
                for path, duration, s in zip(paths, timers, calls):
                    mapped, prior = arm, old
                    if arm in policies:
                        hint = hints[arm]
                        mapped = ("ABfixed", "ABauto")[policies.index(arm) % 2]
                        need(len(s) == 16, "Missing extension receipt")
                        prior = hint.cause if mapped == "ABauto" else None
                        if mapped == "ABauto":
                            hint.step(s[15], s[7], s[3], s[4], s[5], s[6])
                        else:
                            extended, renewed, ns_extra = s[15]
                            need(extended is renewed is False and proof.natural(ns_extra) and ns_extra == 0,
                                 "Fixed policy extended")
                        s = s[:15]
                    spent += check.validate_launch(path, s, mapped, stateless, duration, prior)
                    if arm == "ABauto":
                        old = s[5] if s[6] else None
                    need(path not in ("B", "I") or arm in live, "No previous checkpoint")
                    if arm not in stateless and path in ("B", "I", "F") and s[5] is None:
                        live.add(arm)
                    else:
                        live.discard(arm)
                need(spent == guard and rss == max(s[1] for s in calls) and retained % 1024 == 0
                     and bool(retained) == (arm in live), "Detached guards, RSS or retained bytes")
    results.usage(dict(usage=g["usage"], rounds=direct))
    need(proof.digest(manifest) == g["pdf_manifest"], "Mismatched publication")


def validate_series(data, report, series, engine):
    info = header(series, engine)
    need({k: v for k, v in data.items() if k != "groups"} == info and
         tuple(g["id"] for g in data["groups"]) == bench.SETS[series] and
         len({g["raw"] for g in data["groups"]}) == len(bench.SETS[series]), "Unmatched timing inventory")
    for g in data["groups"]:
        validate_group(g, report["cases"][g["id"]], info)


def from_shards(folder, report, series, engine):
    keys = bench.SETS[series]
    need(sorted(p.stem for p in folder.glob("*.json")) == sorted(keys), "Incomplete timing shards")
    info = header(series, engine)
    groups = []
    for key in keys:
        item = pack(check.read(folder/(key+".json")), report["cases"][key], info)
        need(item["id"] == key, "Swapped shard")
        groups.append(item)
    return dict(info, groups=groups)


def costs(groups, arms, stateless=bench.DIRECT, policies=bench.POLICY):
    result = {}
    for a in arms:
        records, closes, openings, waits, pending = [], [], [], [], Counter()
        for g in groups:
            launches = iter(g["rounds"])
            for block in g["blocks"]:
                opening, close = block["costs"][arms.index(a)]
                openings.append(opening)
                closes.append(close)
                for step in block["steps"]:
                    for row in step:
                        _, calls, _ = next(launches)
                        if row[0] != a:
                            continue
                        waits.append(row[2])
                        for path, s in zip(row[9], calls):
                            pending["passes"] += 1
                            pending["body"] += path == "B"
                            pending["initial"] += path == "I"
                            pending["full"] += path not in ("B", "I")
                            pending[s[0]+"_loads"] += 1
                            if a not in stateless:
                                pending["retired"] += bool(s[5])
                                pending["skipped"] += path == "previous-denial"
                                if a in policies:
                                    extended, renewed, ns = s[15]
                                    pending["renewed"] += renewed
                                    pending["extra_skips"] += extended and s[3] == "full"
                                    pending["renewal_ns"] += ns
                                pending["refused"] += s[3] == "refused"
                                pending["fresh_attempts"] += (path not in ("B", "I") and
                                                              (path in ("F", "no-boundary") or bool(s[5])))
                                records.append([s[7] or 0, s[8], s[9] or 0, s[10] or 0])
        def ms(values):
            return check.old.stats.values([t/1e6 for t in values])
        result[a] = dict(counts=dict(pending), open=ms(openings), close=ms(closes), requests=ms(waits))
        if records:
            for name, nums in zip(("select", "guard", "preflight", "reap"), zip(*records)):
                result[a][name] = ms(nums)
    return result


def comparison(groups, arms, baseline, targets, phases, cold):
    from statistics import mean
    data = check.arena_results.compare(groups, phases, baseline, targets, arms=arms, cold=cold)
    for arm, stats in data.items():
        deltas = []
        for group in groups:
            def duration(name):
                ns = []
                for block in group["blocks"]:
                    begin, end = block["costs"][arms.index(name)]
                    wall = sum(next(r[2] for r in block["steps"][i] if r[0] == name) for i in phases)
                    wall += (begin if 0 in phases else 0)+(end if cold or 3 in phases else 0)
                    ns.append(wall)
                return mean(ns)/(1 if len(phases) == 4 else len(phases))
            deltas.append((duration(arm)-duration(baseline))/1e6)
        stats.update(delta_ms=round(mean(deltas), 4),
                     ci_ms=[round(x, 4) for x in check.old.stats.prior.interval(deltas)] if len(deltas) > 1 else None)
        stats.pop("projects")
    return data


def timings(data, cases):
    arms, groups, cold = data["arms"], data["groups"], data["cold"]
    totals = dict(deliveries=sum(len(g["rounds"]) for g in groups),
                  passes=sum(len(r[0]) for g in groups for r in g["rounds"]),
                  identical=sum(r[1] == "=" for g in groups for b in g["blocks"]
                                for step in b["steps"] for r in step))
    report = dict(totals=totals, paired_ns=results.pairs(data), costs=costs(groups, arms))
    if data["series"] == "main":
        # Classify by the separate, audited history, never by measured latency.
        body = {k for k, c in cases.items() if not c["failed"]
                and any(p[0] == "B" for rev in c["audit"] for p in rev[5])}
        for key, flag in (("with_body", True), ("without_body", False)):
            sample = [g for g in groups if (g["id"] in body) == flag]
            report[key] = dict(keys=[g["id"] for g in sample], costs=costs(sample, arms))
            report[key].update(comparison(sample, arms, "ABfixed25", ["ABauto25"], check.PHASES["session"], cold))
    for name, phases in check.PHASES.items():
        if cold and name != "first":
            continue
        chosen = groups if name != "tail" else [g for g in groups if g["id"] in bench.TAIL]
        if not chosen:
            continue
        table = report[name] = comparison(chosen, arms, "stock", arms, phases, cold)
        pairs = [("NL", "NL25"), ("NL", "bulk"), ("NL25", "bulk"), ("ABfixed25", "ABauto25")]
        if data["series"] == "main":
            pairs.extend((before, "ABauto25") for before in bench.LEGACY)
        for before, after in pairs:
            table[after+"-"+before] = comparison(chosen, arms, before, [after], phases, cold)[after]
    return report


def read(path, label, trial):
    if not trial:
        need(FROZEN.get(label) == sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
             "Different frozen evidence")
    return check.read(path)


def main(args):
    folder, trial = args.folder, args.trial
    if args.source:
        need(trial, "A fresh export needs --trial")
        folder.mkdir()
        report = gather(sorted(args.source.glob("proof*/proof.json")))
        validate(report)
        study.save(folder/"audit25.json", report)
    report = read(folder/"audit25.json", "audit", trial)
    validate(report)
    cases = report["cases"]
    output = {k: tallies(c for c in cases.values() if (c["group"] == "holdout25") == held)
              for k, held in (("history", False), ("external", True))}
    if not args.audit_only:
        _, engine = registration()
        seen = set()
        for series in bench.SETS:
            path = folder/(series+"25.json")
            if args.source:
                data = from_shards(args.source/("final-"+series), report, series, engine)
                validate_series(data, report, series, engine)
                results.save(path, data)
            data = read(path, series, trial)
            validate_series(data, report, series, engine)
            keys = {g["raw"] for g in data["groups"]}
            need(not seen & keys, "Repeated measured blocks")
            seen.update(keys)
            if not args.validate_only:
                output[series] = timings(data, cases)
    print(json.dumps(output, separators=(",", ":")))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--source", type=Path)
    p.add_argument("--trial", action="store_true")
    p.add_argument("--audit-only", action="store_true")
    p.add_argument("--validate-only", action="store_true")
    main(p.parse_args())
