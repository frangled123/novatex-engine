#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Bind full per-pass receipts to frozen inputs, independently of wall-clock estimates."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import NamedTuple

if __package__:
    from . import arena_results as old, witness_benchmark as exp, witness_corpus as corpus
else:
    import arena_results as old
    import witness_benchmark as exp
    import witness_corpus as corpus

base = old.base
require = base.require
ARMS = exp.ARMS
OPTIONS = dict(arms=ARMS, stateless=exp.STATELESS)
JOINT = "ABZLD"
EVENTS = tuple(exp.boot.verify.witness.EVENTS)
STARTUP = [3, 4, 489056, 7, 1334394]
FORMAT = [5582697, 15385854, 1235926, 9217136]
# engine/checkpoint.inc bounds body holders independently of the optional seed.
MAX_BODY = 6
MAX_INPUT = 16 << 20


def digest(value):
    return sha256(json.dumps(value, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def sha(s):
    return isinstance(s, str) and re.fullmatch("[0-9a-f]{64}", s) is not None


def receipt(row):
    reads = row["all_reads"] if "all_reads" in row else [s["order"] for s in row["samples"]]
    require(len(reads) == row["passes"] and reads[-1] == row.get("final_read", reads[-1]),
            "Missing pass or last read")
    return [row["evidence"], row["write_order"], reads, row["inventory"], row["visual"], row["pages"],
            row["generated"], row["warnings"], row["outputs"]]


def check_receipt(values, count, visual, pages):
    proof, writes, reads, inventory, pixels, total, files, warnings, outputs = values
    require(sha(proof) and sha(inventory) and sha(pixels) and pixels == visual and total == pages > 0
            and count == len(reads) > 0 and writes and all(isinstance(s, str) for s in writes)
            and all(sha(h) for h in files.values()) and all(isinstance(w, str) for w in warnings)
            and digest(values[1:]) == proof, "Unbound receipt")
    for r in reads:
        require(isinstance(r, list) and len(r) == 5 and sha(r[0]) and sha(r[1]) and
                all(type(n) is int and n >= 0 for n in r[2:]) and r[2] >= max(1, *r[3:]), "Invalid read order")
    names = Counter(writes)
    pdf, = set(outputs)-set(files)
    require(pdf.endswith(".pdf") and names[pdf] == count and all(n == names[k] for k, n in outputs.items())
            and set(files) < set(outputs) and all(names[pdf[:-4]+ext] == count for ext in (".log", ".fls"))
            and all(not re.search(r"[/\\\x00]", k) for k in names), "Invalid close counts")


def launch(sample):
    return [sample["candidate"], sample["kernel"], sample["loader"], sample.get("startup", "off"),
            sample.get("retired"), sample.get("validation", {}).get("retained_bytes", 0)]


def activity(item):
    rows = []
    for row in item["rows"]:
        if not row.get("passes") or row["arm"] != "checkpoint":
            continue
        details = []
        for sample in row["samples"]:
            events = [sample["events"][k] for k in EVENTS] if "events" in sample else None
            details.append([launch(sample), events, sample.get("inflate"), sample.get("boot"),
                            sample.get("spans"), sample.get("buffers")])
        rows.append([receipt(row), details])
    return rows


def dispatch(path, arm, call):
    enabled, kernel, loader, startup, retired, copy = call
    resume = path in ("I", "B")
    # During execution a retirement closes the save gate, but the pass
    # still used its requested modules. A preflight rejection did not.
    running = path in ("I", "B", "F", "no-boundary") or bool(retired)
    allowed = path in ("dynamic", "dynamic-auxiliary", "unknown-output", "empty-or-open-cache",
                       "no-aux", "font-changed", "cache-changed")
    require(type(enabled) is type(kernel) is bool and type(copy) is int and
            0 <= copy <= exp.guard_cost.dependencies.LIMIT and (arm == JOINT or not copy)
            and (retired is None or isinstance(retired, str) and retired and
                 (resume or path == ("unknown-output" if retired == "unknown-output" else "dynamic")))
            and kernel == ("K" in arm and (running or path == "no-aux"))
            and enabled == (running or kernel or allowed and "Z" in arm),
            "Wrong native execution")
    stage = "inherited" if resume else "fresh"
    require(loader == (stage if enabled and "Z" in arm else "off") and
            startup == (stage if enabled and "L" in arm else "off"), "Wrong startup accounting")
    return running


def natural(n):
    return type(n) is int and n >= 0


class Holder(NamedTuple):
    seed: bool
    totals: tuple
    prefix: tuple | None = None


def check_execution(p, events, stack, pages, first_revision, final, running):
    path, depth, invalidated, saved, pos, work, retired = p
    resume = path in ("I", "B")
    require(isinstance(path, str) and path and all(map(natural, p[1:5])) and
            bool(depth) == bool(pos) == resume and depth <= pos and pos+saved <= MAX_INPUT and
            isinstance(work, list),
            "Invalid checkpoint coordinates")
    if not running:
        require(not work and events is None and not (invalidated or saved), "Fallback claimed execution")
        stack.clear()
        return

    require(isinstance(events, list) and len(events) == len(EVENTS) and all(map(natural, events)) and
            min(events[0], events[1], events[3]) > 0 and len(work) == 6 and all(map(natural, work)),
            "Invalid execution counters")
    old, lines, skipped, new, current, shipped = work
    totals = old+new, lines+current, skipped+shipped
    # The line witness and captures include the inherited prefix. Earlier
    # convergence passes can ship fewer pages than the final PDF.
    require(new > 0 and totals[0] < 1 << 63 and totals[1] <= events[0] and
            totals[2] <= pages and (not final or totals[2] == pages) and
            depth+invalidated == len(stack) and depth+saved <= events[EVENTS.index("captures")],
            "Execution exceeds observed work or live stack")
    if depth:
        holder = stack[depth-1]
        prefix = pos, tuple(work[:3])
        require(all(a <= b for a, b in zip(prefix[1], holder.totals)) and
                holder.prefix in (None, prefix), "Different saved prefix")
        if path == "I":
            require(first_revision and holder.seed and depth == 1 and not (lines or skipped),
                    "Invalid initialization")
        else:
            require(not holder.seed and old > 0 and lines > 0, "Missing body prefix")
        # A surviving checkpoint keeps its input offset and cumulative
        # counters, even if the next edit pops several younger holders.
        for level, other in enumerate(stack, 1):
            if other.prefix is not None and level != depth:
                before, after = (other.prefix, prefix) if level < depth else (prefix, other.prefix)
                require(after[0]-before[0] >= abs(level-depth) and
                        all(a <= b for a, b in zip(before[1], after[1])),
                        "Reversed checkpoint order")
        stack[depth-1] = holder._replace(prefix=prefix)
    else:
        require(not any(work[:3]), "Full pass claimed a prefix")

    del stack[depth:]
    # The initial worker can save only the convergence root. After a
    # restore the backend allows six additional body checkpoints.
    initial = first_revision and path == "F" and not current
    require((path != "F" or saved) and (path != "no-boundary" or not saved) and
            (not initial or saved == 1) and depth+saved <= MAX_BODY+bool(stack and stack[0].seed),
            "Invalid saved depth")
    if retired:
        stack.clear()
    else:
        stack.extend([Holder(initial, totals)] * saved)


def check_activity(checks, rows, mode):
    require(len(rows) == len(checks), "Missing counters")
    stack = []
    for index, (audit, (document, samples)) in enumerate(zip(checks, rows)):
        passes = audit[5]
        require(sha(audit[1]) and sha(audit[3]) and natural(audit[2]) and
                audit[4] == document[0] and len(samples) == len(passes), "Lost audit")
        check_receipt(document, len(samples), document[4], audit[2])
        for i, (p, sample) in enumerate(zip(passes, samples)):
            call, events, fmt, boot, spans, peak = sample
            path, _, _, _, _, execution, _ = p
            running = dispatch(path, mode, call)
            check_execution(p, events, stack, audit[2], index == 0, i == len(passes)-1, running)
            require((not execution or call[0]) and call[4] == p[6] and
                    fmt == (FORMAT if call[2] == "fresh" else None) and
                    boot == (STARTUP if call[3] == "fresh" else None) and
                    (spans is not None) == call[1] and (peak is not None) == bool(fmt), "Incorrect audited switches")
            if peak is not None:
                require(isinstance(peak, list) and len(peak) == 4 and all(map(natural, peak)) and
                        peak[0] >= fmt[0] and peak[1] >= fmt[1] and peak[3] >= peak[2] > 0, "Format peak")
            if spans is not None:
                require(isinstance(spans, list) and len(spans) == 2 and all(map(natural, spans)) and
                        min(spans) > 0 and (not execution or spans[1] == execution[0]+execution[3]),
                        "Wrong kernel total")

MODAL = frozenset(("caption", "newsletter", "numbering", "node-callback", "slides"))
AGAIN = old.AGAIN | {"transects", "lua-tinyyaml", "pgfplotsexample"}
EMPTY = (old.EMPTY - {"bulletin"}) | {"literature", "slides"}
# At least ten pages. First change starts at or after three quarters
# of the input, including the last chapter of a multi-file manuscript.
TAIL = frozenset(("logbook", "field", "configuration", "numbering", "test-microtype", "mooring", "transects"))


def collect(proofs):
    results, controls = {}, {}
    proof_build = None
    for report in proofs:
        proof_build = proof_build or report["build"]
        require(report["complete"] and report["build"] == proof_build and proof_build["audit"],
                "Incomplete or mixed audit")
        mode = report["mode"]
        for key, item in report["results"].items():
            checked = base.audit(item)
            material = activity(item)
            if not item.get("unsupported"):
                check_activity(checked, material, mode)
            if mode == JOINT:
                require(key not in results, "Duplicate history")
                results[key] = (item["group"], item["index"], checked, material)
            else:
                require(mode in exp.boot.verify.MODES and key in MODAL and
                        key not in controls.setdefault(mode, {}), "Unexpected modal audit")
                controls[mode][key] = [checked, material]
    return proof_build, results, controls


def pack(group, checks, cold):
    kind, index, audited, counters = checks
    require((group["group"], group["index"]) == (kind, index), "Wrong manuscript")
    item = base.compact(group, audited, cold, **OPTIONS)
    if not cold:
        item["activity"] = counters
    item["receipts"] = [receipt(r) for r in group["rows"] if r["arm"] == "stock" and r["outcome"] == "ok"]
    item["rounds_ns"] = [[p[0] for p in r["passes_detail"]] for r in group["rows"]]
    item["launches"] = [r["dispatch"] for r in group["rows"] if r.get("dispatch")]
    return item


def check_passes(arm, first, durations, count, paths, total, rss, state, guard, repeat, publish):
    require(all(map(natural, (count, total, rss, state, guard, repeat, publish))) and
            isinstance(durations, list) and isinstance(paths, list) and
            count == len(durations) == len(paths) > 0 and rss > 0 and
            all(natural(t) and t > 0 for t in durations) and
            all(isinstance(s, str) and s for s in paths) and
            repeat == sum(durations[1:]) and guard <= sum(durations) <= total-publish,
            "Missing or changed pass")
    base.plan.native_cost(arm, first, paths, total, guard, repeat, publish)
    if arm in exp.STATELESS:
        require(not guard and paths == ["F"]*count, "Unexpected restore")


def validate_group(group, warm, cold):
    base.check_group(group, ARMS, cold, stateless=exp.STATELESS)
    require(all(group[k] == warm[k] for k in ("index", "group", "id", "failed")), "Detached control")
    failed = group["failed"]
    if not cold:
        require(group["audit"] == warm["audit"] and group["activity"] == warm["activity"] and
                group["edits"] == warm["edits"], "Different history")
        if not failed:
            check_activity(group["audit"], group["activity"], JOINT)
        else:
            require(group["activity"] == [], "Failed audit claimed a delivery")
    else:
        require(not failed, "Cold failure in statistics")
        base.revisions(group, warm["audit"], True)
    receipts = group["receipts"]
    width = len(group["references"])
    require(len(receipts) == 2*width and receipts[:width] == receipts[width:], "Missing or changed reversal")
    selected = [(row, detail) for row, detail in zip(warm["audit"], warm["activity"])
                if row[0] not in ("undo", "redo", "unchanged")]
    if not failed:
        for phase, reference in enumerate(group["references"]):
            audited, (document, _) = selected[phase]
            visual = warm["references"][phase][3]
            require(reference[:2] == warm["references"][phase][:2] and
                    (cold or reference[3] == visual and sha(reference[4])) and
                    sha(reference[0]) and visual == document[4], "Reference changed")
            observed = receipts[phase]
            check_receipt(observed, len(audited[5]), visual, audited[2])
            # Resource hashes can change with an independent lab's path.
            # Order of writes, generated files and counts must not change.
            require(observed[1] == document[1] and observed[4:] == document[4:], "Different audited output")
    pos = dispatch_id = 0
    for block in group["blocks"]:
        require(all(natural(t) for pair in block["costs"] for t in pair), "Invalid session overhead")
        for phase, step in enumerate(block["steps"]):
            for row in step:
                arm, _, total, count, rss, state, guard, repeat, publish, paths, prefix = row
                require(pos < len(group["rounds_ns"]), "Lost pass details")
                durations = group["rounds_ns"][pos]
                pos += 1
                if failed:
                    require(publish is None and prefix == "", "Failed delivery claimed publication")
                    if durations == []:
                        require(failed.startswith(("missing-font-", "missing-input-")) and
                                all(map(natural, row[2:8])) and count == 1 and paths == [] and
                                not (rss or state or guard or repeat), "Missing failure evidence")
                        continue
                    check_passes(arm, True, durations, count, paths, total, rss, state, guard, repeat, 0)
                    continue
                check_passes(arm, phase == 0, durations, count, paths, total, rss, state, guard, repeat, publish)
                require(count == len(receipts[phase][2]) and prefix == receipts[phase][0][:16],
                        "Detached pass receipt")
                if arm in exp.HOLDERS:
                    calls = group["launches"][dispatch_id]
                    dispatch_id += 1
                    require(len(calls) == count, "Missing dispatch record")
                    for path, call in zip(paths, calls):
                        dispatch(path, arm, call)
    require(pos == len(group["rounds_ns"]) and dispatch_id == len(group["launches"]),
            "Extra pass or launch")


def selection(groups, older):
    _, chosen, saved = corpus.registration()
    require(len(groups) == 71 and len(older) == 32, "Changed selection")
    for group, previous in zip(groups, older):
        require(all(group[k] == previous[k] for k in ("id", "index", "group", "edits", "failed")) and
                [r[:3] for r in group["audit"]] == [r[:3] for r in previous["audit"]] and
                [r[3] for r in group["references"]] == [r[3] for r in previous["references"]],
                "Lost historical control")
    distinct = [k for k in chosen if k != "boundary"]
    for i, (group, key) in enumerate(zip(groups[32:], distinct), 32):
        require(group["index"] == i and group["id"] == key and group["group"] == chosen[key]["group"] and
                not group["failed"] and len(group["audit"]) == 4 and
                [[r[1], len(a[5]), r[3], r[0]] for r, a in zip(group["references"], group["audit"])]
                == saved["edits"][key], "Different stock qualification")


def validate(data):
    base.validate(data, cold_arms=ARMS, **OPTIONS)
    before = base.load(corpus.DATA/"arena.json")
    selection(data["warm"], before["warm"])
    b = data["builds"]
    require(b["legacy"] == before["builds"]["legacy"] and b["previous"] == before["builds"]["engine"] and
            b["engine"]["erased"] == b["engine"]["inputs"]["reference"] and
            all(b["engine"]["generated"][k] == b["audit"]["generated"][k]
                for k in ("tables", "rules", "modules", "data", "size")) and
            b["engine"]["generated"]["tables"] == exp.build.TABLES and data["events"] == list(EVENTS),
            "Different historical anchor or startup")
    originals = {g["id"]: g for g in data["warm"]}
    check_stopped(data, originals)
    for name, keys in (("repeats", AGAIN), ("cold", EMPTY)):
        require(len(data[name]) == len(keys) and {g["id"] for g in data[name]} == keys, "Lost repeat")
    for name in ("warm", "cold", "repeats"):
        for group in data[name]:
            validate_group(group, originals[group["id"]], name == "cold")
    require(data["controls"].keys() == set(exp.boot.verify.MODES), "Missing operating mode")
    for arm, entries in data["controls"].items():
        require(entries.keys() == MODAL, "Unbalanced mode check")
        for key, (checks, details) in entries.items():
            ref = originals[key]
            require([r[:3] for r in ref["audit"]] == [r[:3] for r in checks] and
                    all(a[0][1] == b[0][1] and a[0][4:] == b[0][4:] for a, b in zip(details, ref["activity"])),
                    "Unmatched mode check")
            check_activity(checks, details, arm)

def stopped(report, builds):
    require(report["cold"] and not report["finished"] and report["arms"] == list(ARMS) and
            all(report[k] == b for k, b in builds.items() if k not in ("isolated", "audit")),
            "Detached cold rejection")
    group, = report["groups"]
    require(group["cold"] and not group["completed"], "Finished cold sample")
    rows = group["rows"]
    return dict(id=group["id"], revision=group["references"][0][0],
                differences=rows[-1]["differences"], attempts=rows)


def check_stopped(data, originals):
    # No renormalization of XITS order or using just a successful prefix.
    seen = set()
    for entry in data["excluded"]:
        key = entry["id"]
        require(key not in seen and key in originals and not originals[key]["failed"], "Unmatched rejection")
        seen.add(key)
        group = originals[key]
        order = [(block, arm) for block in (0, 1) for arm in base.plan.schedule(group["index"], block, ARMS)[0]]
        rows = entry["attempts"]
        first = group["activity"][0][0]
        require(rows and [(r["block"], r["arm"]) for r in rows] == order[:len(rows)] and
                all(r["key"] == key and r["phase"] == "first" and r["ns"] > 0 and
                    r["passes"] == len(first[2]) and r["write_order"] == first[1] and
                    r["bytes"] in ("identical", "xref-id-only") and
                    [r[k] for k in ("visual", "pages", "generated", "warnings", "outputs")] == first[4:] and
                    r["revision"] == entry["revision"] for r in rows) and
                all(r["outcome"] == "ok" for r in rows[:-1]) and rows[-1]["outcome"] == "difference" and
                entry["differences"] == rows[-1]["differences"] == ["recorded external inputs"],
                "Changed terminal rejection")
        for row in rows:
            details = row["passes_detail"]
            require(all(mode in ("initial", "body", "full") and
                        (not why or mode == "full" and why not in ("I", "F", "B"))
                        for _, mode, why in details), "Invalid rejected pass")
            check_passes(row["arm"], True, [s[0] for s in details], row["passes"],
                         [why or base.PATHS[mode] for _, mode, why in details],
                         row["ns"], row["rss"], row["state"], row["guard_ns"], row["repeat_ns"], row["publish_ns"])
    require(seen == {"bulletin"}, "Lost independent cold diagnosis")


def export(proofs, measurements, repeats, rejected):
    proof_build, cases, controls = collect(proofs)
    data = dict(fields=list(base.FIELDS), arms=list(ARMS), cold_arms=list(ARMS),
                warm=[], cold=[], repeats=[], controls=controls, events=list(EVENTS))
    identity = None
    for name, reports in (("warm", measurements), ("repeats", repeats)):
        for report in reports:
            require(report["finished"] and report["isolated"] and report["arms"] == list(ARMS)
                    and (not report["cold"] or name == "warm"), "Incomplete or unexpected block")
            meta = {k: report[k] for k in ("arch", "isolated", "format", "trees", "engine", "legacy", "previous")}
            identity = identity or meta
            require(meta == identity, "Different measurement environments")
            for group in report["groups"]:
                data["cold" if report["cold"] else name].append(pack(group, cases[group["id"]], report["cold"]))
    require(cases.keys() == {g["id"] for g in data["warm"]}, "Untimed audit")
    for name in ("warm", "cold", "repeats"):
        data[name].sort(key=lambda g: g["index"])
    data["builds"] = dict(identity, audit=proof_build)
    data["excluded"] = [stopped(r, identity) for r in rejected]
    validate(data)
    return data


def compare(groups, phases, baseline="stock", targets=(JOINT,), cold=False):
    estimates = old.compare(groups, phases, baseline, targets, cold=cold, arms=ARMS)
    for item in estimates.values():
        changes = [b-a for a, b, _, _ in item["projects"].values()]
        item["change_ms"] = base.stats.values(changes)
        item["change_ms_ci"] = ([round(t, 4) for t in base.stats.prior.interval(changes)]
                                if len(changes) > 1 else None)
    return estimates


def coverage(groups, arm=JOINT):
    first = [r for g in groups for r in base.visits(g, arm, [0])]
    edits = [r for g in groups for r in base.visits(g, arm, (1, 2, 3))]
    paths = Counter(r[9][0] for r in edits)
    return dict(first=Counter(path for r in first for path in r[9]), edits=paths,
                body_percent=round(100*paths["B"]/len(edits), 2),
                guard_ms=base.stats.values([r[6]/1e6 for r in edits]),
                extra_pass_ms=base.stats.values([r[7]/1e6 for r in first]),
                closing_ms=base.stats.values([b["costs"][ARMS.index(arm)][1]/1e6
                                              for g in groups for b in g["blocks"]]),
                all_paths=Counter(path for r in first+edits for path in r[9]))


def detail(groups):
    by_arm = {a: Counter() for a in exp.HOLDERS}
    for g in groups:
        arms = (r[0] for block in g["blocks"] for step in block["steps"] for r in step if r[0] in by_arm)
        for arm, calls in zip(arms, g["launches"], strict=True):
            active = by_arm[arm]
            for enabled, kernel, z, l, why, copy in calls:
                active["passes"] += 1
                active["original"] += int(not enabled)
                active["K"] += int(kernel)
                active["Z-"+z] += 1
                active["L-"+l] += 1
                active["max_copy"] = max(active["max_copy"], copy)
                if why:
                    active["retired-"+why] += 1
    return by_arm


def independent():
    older = {r[1] for r in base.load(corpus.DATA/"arena-profile.json")["screening"]}
    original, chosen, _ = corpus.registration()
    fresh = {key for key in chosen.keys() & original.keys() if original[key]["digest"] not in older}
    require(len(fresh) == 18, "Lost new external sources")
    return fresh


def strata(groups):
    blind = independent()
    sampled = set(corpus.registration()[0])
    sets = {"original": [], "added": [], "new_external": [], "earlier_held": [],
            "external": [], "fixtures": [], "restored": [], "fallback": [], "mixed": []}
    for g in groups:
        name = g["id"]
        sets["original" if g["index"] < 32 else "added"].append(g)
        if name in blind:
            sets["new_external"].append(g)
        if name in old.INDEPENDENT:
            sets["earlier_held"].append(g)
        if g["index"] >= 32:
            sets["external" if name in sampled else "fixtures"].append(g)
        hits = sum(r[9][0] == "B" for r in base.visits(g, JOINT, (1, 2, 3)))
        sets["restored" if hits == 6 else "mixed" if hits else "fallback"].append(g)
        sets.setdefault("type-"+g["group"], []).append(g)
    return {k: v for k, v in sets.items() if v}


def summarize(data):
    validate(data)
    groups = [g for g in data["warm"] if not g["failed"]]
    require(len(groups) == 65 and TAIL <= {g["id"] for g in groups}, "Incomplete cohort")
    report = dict(failed={g["id"]: g["failed"] for g in data["warm"] if g["failed"]},
                  excluded=[g["id"] for g in data["excluded"]], coverage={a: coverage(groups, a) for a in ARMS},
                  dispatch=detail(groups), cold_dispatch=detail(data["cold"]),
                  revisions=sum(len(g["audit"]) for g in groups),
                  audited_passes=sum(len(row[5]) for g in groups for row in g["audit"]),
                  timed=sum(len(g["rounds_ns"]) for n in ("warm", "cold", "repeats") for g in data[n]))
    phases = base.PHASES | {"third": [3]}
    report["overall"] = {k: compare(groups, p, targets=ARMS) for k, p in phases.items()}
    report["tail"] = compare([g for g in groups if g["id"] in TAIL], [1], targets=ARMS)
    report["cold"] = compare(data["cold"], [0], targets=ARMS, cold=True)
    report["repeats"] = {k: compare(data["repeats"], p, targets=ARMS) for k, p in phases.items()}
    report["contrasts"] = {b: {k: compare(groups, phases[k], b, targets)
                                for k in ("first", "sustained", "session")}
                           for b, targets in (("oldAB", ("AB", "ABZ", "ABKZ", JOINT)),
                                              ("priorABKZ", ("ABKZ", JOINT)), ("AB", ("ABZ", "ABK", "ABKZ")),
                                              ("ABZ", ("ABKZ", JOINT)), ("off", ("Z", "ZL", "K")))}
    report["strata"] = {k: dict(coverage=coverage(g),
                                 **{n: compare(g, phases[n])[JOINT] for n in ("first", "sustained", "session")})
                        for k, g in strata(groups).items()}
    return report


def inputs(paths, filename):
    for path in paths or ():
        yield base.load(path/filename)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--read", type=Path)
    group.add_argument("--measurements", nargs="+", type=Path)
    for arg in ("proof", "repeats", "rejected"):
        parser.add_argument("--"+arg, nargs="+", type=Path)
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    data = base.load(args.read) if args.read else export(inputs(args.proof, "proof.json"),
            inputs(args.measurements, "measurements.json"), inputs(args.repeats, "measurements.json"),
            inputs(args.rejected, "measurements.json"))
    summary = summarize(data)
    if args.save:
        with args.save.open("w", encoding="utf-8") as output:
            base.save(data, output)
    print(json.dumps(summary, sort_keys=True, indent=2))
