#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Recompute round 32 from compact public observations, without a TeX installation."""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import random
import re
from statistics import mean, median

DATA = Path(__file__).resolve().parents[1]/"benchmarks/general/round32"
FIELDS = ("pages pdf size_pt text positions pixels fonts font_resources font_runs mapping geometry "
          "links label bookmarks structure images gid files warnings").split()
RELAXED = {"files", "warnings", "font_resources"}
BODY = {"text", "mapping", "links", "bookmarks", "structure", "label", "images"}
ARMS = "stock retex texres auto tenkana bulk withdraw store run".split()
HISTORY = "clean stock retex texres auto tenkana run withdraw store bulk".split()
PANEL = "tide logbook node-callback parabola pgfplotsexample etb-exam etb-report news25 bibliography".split()


def require(value, why):
    if not value:
        raise ValueError(why)


def read(path):
    return json.loads(path.read_bytes())


def publish(source, target):
    """Intern repeated SHA-256 values per project. Raw command output never leaves out/."""
    target.mkdir(exist_ok=True)
    items = read(source/"lab/inputs.json")
    for phase in ("screen3", "timed", "probes"):
        groups = {}
        for file in sorted((source/phase).glob("*.json")):
            raw, table = read(file), {}

            def compact(x):
                if isinstance(x, list):
                    return [compact(a) for a in x]
                if not isinstance(x, dict):
                    return x
                obj = {k: compact(v) for k, v in x.items() if k not in ("raw", "local", "fields", "restored")}
                if "local" in x and x["local"] in ("Dependency changed during restore", "Stale prefix",
                                                  "missing-log", "no-pdf", "input-changed",
                                                  "No convergence or ambiguous pass count"):
                    obj["diagnosis"] = x["local"]
                if file.stem == "repair" and not obj.get("location") and x.get("local"):
                    obj["location"] = re.findall(r"(?:control|fault)\.tex:(\d+)|^l\.(\d+)", x["local"], re.M)[:3]
                for name in ("fields", "restored"):
                    if x.get(name):
                        f = x[name]
                        keys = FIELDS if name == "fields" else FIELDS[:-2]
                        require(set(f) == set(keys), "partial profile")
                        obj[name] = [f[k] if k == "pages" else table.setdefault(f[k], len(table)) for k in keys]
                return obj

            group = dict(jobs=compact(raw), hashes=list(table))
            if phase == "screen3":
                if file.stem in items:
                    kind, entry, why, rows = items[file.stem]
                    revisions = [r[:2] for r in rows]
                else:
                    kind, entry, why = "arxiv", "main.tex", None
                    revisions = [["first", raw[0]["rows"][0]["revision"]]]
                group.update(group=kind, prior=why, entry=entry, revisions=revisions)
            groups[file.stem] = group
        out = target/("screen.json" if phase == "screen3" else phase+".json")
        lines = [json.dumps(k)+":"+json.dumps(v, separators=(",", ":")) for k, v in groups.items()]
        with out.open("x", encoding="ascii", newline="\n") as f:
            f.write("{\n"+",\n".join(lines)+"\n}\n")


def compare(ref, row, hashes):
    """Recheck the recorded decision independently of the runner."""
    require(ref["revision"] == row["revision"] and ref["edit"] == row["edit"], "revision mismatch")
    if "fields" not in row:
        require(row.get("error"), "missing proof")
        return
    a, b = ref["fields"], row["fields"]
    require(len(a) == len(b) == len(FIELDS) and min(a[0], b[0]) > 0, "incomplete PDF profile")
    require(all(0 <= i < len(hashes) for i in a[1:]+b[1:]), "invalid digest")
    diff = [k for k, x, y in zip(FIELDS, a, b) if k not in ("gid", "pdf") and x != y]
    require(row["diff"] == diff and (row["bytes"] == "identical") == (a[1] == b[1]), "wrong differences")
    require(row["ns"] > 0 and row["audit"] >= 0 and all(p[0] > 0 for p in row["proc"]), "invalid clocks")


def grade(row):
    if row.get("error") or "fields" not in row:
        return "failure"
    d = set(row["diff"])
    if d & BODY:
        return "content"
    if d-RELAXED:
        return "layout"
    if d:
        return "surface"
    return "strict"


def fallback(row):
    return any(m in {"plain", "fallback"} for m in row.get("modes", []))


def comparable(row, relaxed=False, policy=False):
    if not policy and fallback(row):
        return False
    return (grade(row) == "strict" or relaxed and grade(row) == "surface") and (
        row["passes"] > 0 or row["edit"] == "unchanged")


def screen(groups):
    counts, rejects = defaultdict(Counter), {}
    for key, group in groups.items():
        jobs, revisions = group["jobs"], group["revisions"]
        require([a["arm"] for a in jobs] == HISTORY[:len(jobs)], "screen order")
        refs = jobs[0]["rows"]
        for r in jobs:
            require(0 < len(r["rows"]) <= len(revisions), "invalid history length")
            require(len(r["rows"]) == len(revisions) or r["rows"][-1].get("error")
                    or r["arm"] == "stock" and r["rows"][-1].get("diff"), "unexplained lost revisions")
            for i, row in enumerate(r["rows"]):
                require(revisions[i] == [row["edit"], row["revision"]], "different input")
                compare(refs[i], row, group["hashes"])
        if len(jobs) < len(HISTORY):
            last = jobs[-1]["rows"][-1]
            require(len(jobs) <= 2 and (group["prior"] or grade(last) != "strict"), "lost arm")
            rejects[key] = [group["prior"], jobs[-1]["arm"], last.get("error"), last.get("diagnosis"),
                            last.get("line"), last.get("diff")]
            continue
        require(not group["prior"] and len(refs) == len(revisions) == len(jobs[1]["rows"])
                and all(grade(x) == "strict" for job in jobs[:2] for x in job["rows"]), "unqualified stock")
        for job in jobs:
            c, rows = counts[job["arm"]], job["rows"]
            c["projects"] += 1
            c["planned"] += len(refs)
            c["missing"] += len(refs)-len(rows)
            c["complete"] += len(rows) == len(refs) and all(comparable(r) for r in rows)
            c["surface_complete"] += len(rows) == len(refs) and all(comparable(r, True) for r in rows)
            for r in rows:
                result = grade(r)
                if result in ("surface", "strict"):
                    if fallback(r):
                        result = "fallback"
                    elif not r["passes"] and r["edit"] != "unchanged":
                        result = "changed_no_run"
                c[result] += 1
                c[r.get("bytes", "no-proof")] += 1
                c["passes"] += r.get("passes") or 0
                c["zero"] += r.get("passes") == 0
                c["changed_hit"] += r.get("passes") == 0 and r["edit"] != "unchanged"
                c.update("mode:"+m for m in r.get("modes", []))
                if r is not rows[0] and r["edit"] != "unchanged" and r.get("modes"):
                    c["resumed_edit"] += r["modes"][0] in {"body", "preamble", "chapter", "line"}
    return {k: dict(v) for k, v in counts.items()}, rejects


def interval(values):
    if len(values) < 2:
        return None
    rng = random.Random(3204)
    samples = sorted(sum(rng.choices(values, k=len(values)))/len(values) for _ in range(10000))
    return [round(samples[i], 4) for i in (249, 9749)]


def costs(groups, phase):
    """Account for all observed requests, including failures. Never use these to rank engines."""
    result = {}
    for arm in ARMS:
        sessions = [run for group in groups.values() if group["jobs"]["series"] == phase
                    for run in group["jobs"]["runs"] if run["arm"] == arm]
        if not sessions:
            continue
        rows = [r for s in sessions for r in s["rows"]]
        proc = [p for r in rows for p in r["proc"] + ([r["bib"]] if "bib" in r else [])]
        events = [r["proc"][0][2]/1e6 for r in rows if r["proc"] and r["proc"][0][2] is not None]
        pss = [r.get("pss", r.get("resident", {}).get("pss")) for r in rows]
        live = [v for v in pss if v is not None]
        overhead = sum(s["open"]+s["close"] for s in sessions)
        result[arm] = dict(attempts=len(rows), strict=sum(comparable(r) for r in rows),
                           failures=sum(grade(r) == "failure" for r in rows), fallback=sum(map(fallback, rows)),
                           passes=sum(r.get("passes") or 0 for r in rows), hits=sum(r.get("passes") == 0 for r in rows),
                           elapsed_s=round((overhead+sum(r["ns"] for r in rows))/1e9, 3),
                           open_close_s=round(overhead/1e9, 3), audit_s=round(sum(r["audit"] for r in rows)/1e9, 3),
                           first_observed=len(events), first_ms=round(median(events), 2) if events else None,
                           max_rss_kib=max((p[1] for p in proc if p[1] is not None), default=None),
                           resident_observed=len(live), max_pss_kib=max(live, default=None))
    return result


def paired(groups, arm, base="stock", phase="full", stage="session", relaxed=False, audit=False, policy=False):
    ratios, raw, left, right, slow, keys = [], [], 0, 0, [], []
    for group in groups.values():
        g = group["jobs"]
        if g["series"] != phase or not g["runs"]:
            continue
        key, n = g["key"], len(g["baseline"])
        series = {}
        for run in g["runs"]:
            name = run["arm"]
            if name not in (base, arm):
                continue
            rows = run["rows"]
            if stage in ("session", "requests"):
                part = rows if len(rows) == n else []
            elif stage == "first":
                part = rows[:1]
            elif stage in ("edits", "body-only"):
                part = [r for r in rows[1:] if r["edit"] != "unchanged"] if len(rows) == n else []
                if stage == "body-only":
                    # In the frozen timed panel, tide's undo and redo change tide.tex.
                    part = [r for r in part if r["edit"] not in ("preamble", "external")
                            and not (key == "tide" and r["edit"] in ("undo", "redo"))]
            elif stage == "beginning":
                part = [r for r in rows[1:] if r["edit"] == "first"]
            elif stage == "export":
                run = run["export"]
                part = run["rows"]
            else:
                part = [r for r in rows if r["edit"] == stage]
            if not part or not all(comparable(r, relaxed, policy) for r in part):
                continue
            costs = [r["ns"]+(r["audit"] if audit else 0) for r in part]
            if stage == "first":
                costs[0] += run["open"]
            if stage in ("session", "export"):
                costs = [sum(costs)+run["open"]+run["close"]]
            series.setdefault(name, []).append(costs)
        if any(len(series.get(name, [])) != 2 for name in (base, arm)):
            continue
        x, y = (sum(series[name], []) for name in (base, arm))
        require(len(x) == len(y), "different paired workload")
        keys.append(key)
        ratios.append(sum(x)/sum(y))
        left += sum(x)
        right += sum(y)
        raw.extend(y)
        if sum(y) > sum(x):
            slow.append(key)
    if not ratios:
        return None
    return dict(n=len(ratios), observations=len(raw), mean=round(mean(ratios), 4), ci=interval(ratios),
                seconds=[round(t/1e9, 3) for t in (left, right)], p50_ms=round(median(raw)/1e6, 2),
                p95_ms=round(sorted(raw)[math.ceil(.95*len(raw))-1]/1e6, 2), slower=slow, matched=keys)


def validate_times(groups, history):
    expected = {phase+"-"+key for phase in ("single", "full", "empty")
                for key in (PANEL if phase != "empty" else ["tide", "parabola"])}
    require(set(groups) == expected, "incomplete timed panel")
    for name, group in groups.items():
        g = group["jobs"]
        key, phase, refs = g["key"], g["series"], g["baseline"]
        require(name == phase+"-"+key, "mislabelled block")
        revisions = history[key]["revisions"]
        if phase != "full":
            revisions = revisions[:1]
        require(0 < len(refs) <= len(revisions), "wrong reference length")
        for i, row in enumerate(refs):
            require(revisions[i] == [row["edit"], row["revision"]], "changed timed input")
            compare(row, row, group["hashes"])
        if not g["runs"]:
            require(refs[-1].get("error"), "missing timed block")
            continue
        require(len(revisions) == len(refs) and all(grade(r) == "strict" for r in refs), "bad timed baseline")
        arms = [a for a in ARMS if phase != "single" or a != "auto"]
        i = PANEL.index(key) % len(arms)
        order = arms[i:]+arms[:i]
        require([r["arm"] for r in g["runs"]] == order+order[::-1], "unpaired order")
        for run in g["runs"]:
            rows = run["rows"]
            require(len(rows) == len(refs) or rows[-1].get("error"), "unexplained gap")
            for i, row in enumerate(rows):
                compare(refs[i], row, group["hashes"])
            if phase == "full":
                require(run["export"]["arm"] == run["arm"] and len(run["export"]["rows"]) == 1,
                        "different export")
                compare(refs[-1], run["export"]["rows"][0], group["hashes"])


def validate_population(groups):
    # Include the two named re-fetches in this published run, outside the timed cohort.
    extra = {"0711.2834v1", "0801.1731v1"}
    require(len(groups) == 130 and extra <= set(groups), "incomplete screen")
    original = [g for g in groups.values() if g["group"] not in ("etb", "distribution", "arxiv", "control32")]
    require(len(original) == 117 and sum(bool(g["prior"]) for g in original) == 17
            and sum(len(g["revisions"]) for g in original if not g["prior"]) == 445,
            "changed previous population")
    require(sum(len(g["revisions"]) for g in groups.values()) == 496, "changed screening denominator")
    for g in groups.values():
        hashes = g["hashes"]
        require(len(set(hashes)) == len(hashes) and all(re.fullmatch("[0-9a-f]{64}", h) for h in hashes),
                "invalid digest table")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("data", type=Path, nargs="?", default=DATA)
    p.add_argument("--pack", type=Path)
    p.add_argument("--phase", choices=("full", "empty", "single"), default="full")
    p.add_argument("--stage", default="session")
    p.add_argument("--base", choices=ARMS, default="stock")
    p.add_argument("--common", choices=ARMS, nargs="+", help="use only projects paired for every named driver")
    p.add_argument("--projects", choices=PANEL, nargs="+", help="show a subset after checking all data")
    p.add_argument("--surface", action="store_true")
    p.add_argument("--audit", action="store_true")
    p.add_argument("--policy", action="store_true", help="include verified fallback latency")
    args = p.parse_args()
    if args.stage == "export" and args.phase != "full":
        p.error("export requires --phase full")
    if args.pack:
        publish(args.pack, args.data)
    history, times = (read(args.data/(s+".json")) for s in ("screen", "timed"))
    validate_population(history)
    stats, rejects = screen(history)
    validate_times(times, history)
    opts = (args.base, args.phase, args.stage, args.surface, args.audit, args.policy)
    keys = set(args.projects or PANEL)
    for arm in args.common or []:
        record = paired(times, arm, *opts)
        keys.intersection_update(record["matched"] if record else [])
    times = {key: v for key, v in times.items() if v["jobs"]["key"] in keys}
    timed = {arm: paired(times, arm, *opts) for arm in ARMS}
    print(json.dumps(dict(screen=stats, rejected=rejects, timed=timed, costs=costs(times, args.phase)), indent=2))


if __name__ == "__main__":
    main()
