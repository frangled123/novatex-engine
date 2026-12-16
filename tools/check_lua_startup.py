#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Check and recompute the project-weighted startup results with Python alone."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
from statistics import mean, median

if __package__:
    from . import lua_trace as trace, review_corpus as corpus
else:
    import lua_trace as trace
    import review_corpus as corpus

need = trace.need
DATA = corpus.PLAN.with_name("lua-startup.json")
MODES = ("stock", "off", "on")
COLUMNS = ("process", "main", *trace.PHASES, *trace.VIEWS, *("n_"+k for k in trace.PATH_COUNTS))
DIGESTS = ("reference", "diagnostic", "header", "builder", "format", "driver", "parser",
           "inputs", "structure", "plan")
COUNTERS = set(trace.PHASE) | trace.PATH | {
    "hits", "slot1", "slot2", "misses", "caught", "unicode", "reread_bytes",
    "input_bytes", "module_bytes", "data_bytes",
}


def natural(n):
    return type(n) is int and n >= 0


def checksum(s):
    return bool(re.fullmatch("[0-9a-f]{64}", s))


def export(reports):
    """Allowlist numbers, registered names and digests. Never copy log strings."""
    out = dict(columns=list(COLUMNS), projects=[])
    for group, path in zip(("study", "holdout"), reports):
        report = json.loads(path.read_text())
        need(report["finished"] and report["group"] == group and report["plan"] == corpus.PIN, "Report")
        need(list(report["results"]) == [p["id"] for p in corpus.register()["projects"]
                                         if p["group"] == group], "Incomplete group")
        hashes = dict(report["stamp"], plan=report["plan"], driver=report["driver"],
                      parser=report["parser"], inputs=trace.digest(report["inputs"]))
        for key, value in hashes.items():
            need(out.setdefault("hashes", {}).setdefault(key, value) == value, "Different builds or inputs")
        original = sum(row[1] for row in report["inputs"][3:])
        delivered = sum(row[3] for row in report["inputs"][3:])
        need(out.setdefault("prefix_delta", original-delivered) == original-delivered, "Prefix")
        for key, project in report["results"].items():
            rows = project["rows"]
            need(len(rows) == 21 and [r["mode"] for r in rows[:3]] == ["warm", "clean", "clean"], "Schedule")
            item = dict(id=key, revisions=[r["revision"] for r in rows[1:3]], controls=[])
            out["projects"].append(item)
            for index, row in enumerate(rows[:3]):
                if row["outcome"] == "blocked":
                    continue
                need(row["revision"] == item["revisions"][int(index == 2)] and row["repeat"] == -1
                     and row["passes"] == len(row["samples"]), "Control revision")
                item["controls"].append([row["ns"], *[s["ns"] for s in row["samples"]]])
            if rows[0]["outcome"] != "ok":
                need(key == "xiaoshan" and "Overfull \\vbox" in rows[0]["error"]
                     and all(r["outcome"] == "blocked" for r in rows[1:]), "Unexpected preparation failure")
                item.update(stop="warm-overfull")
                continue
            need(all(r["outcome"] == "ok" for r in rows), "Incomplete project")
            item["pages"] = [r["pages"] for r in rows[1:3]]
            item["proofs"] = [trace.digest([r["proof"], r["resources"], r["outputs"]]) for r in rows[1:3]]
            item["runs"] = []
            for j in range(9):
                pair = rows[3+2*j:5+2*j]
                mode = pair[0]["mode"]
                run = [mode]
                for revision, row in enumerate(pair):
                    need(row["mode"] == mode and row["repeat"] == j//3 and
                         row["revision"] == item["revisions"][revision] and not row["differences"]
                         and not row["write_changes"] and row["pages"] == item["pages"][revision]
                         and row["passes"] == len(row["samples"]), "Changed output or order")
                    trial = [row["ns"], row["bytes"]]
                    for sample in row["samples"]:
                        obs = [sample["ns"]]
                        if mode == "on":
                            t = sample["trace"]
                            need(t["counts"]["input_bytes"] == original, "Source bytes")
                            need(out.setdefault("counts", t["counts"]) == t["counts"] and
                                 out["hashes"].setdefault("structure", t["structure"]) == t["structure"],
                                 "Different startup work")
                            obs.extend([t["total"], *t["phases"], *t["views"], *t["paths"]])
                        else:
                            need("trace" not in sample, "Active control")
                        trial.append(obs)
                    run.append(trial)
                item["runs"].append(run)
    return out


def verify_sample(values, active):
    need(len(values) == (len(COLUMNS) if active else 1) and all(map(natural, values))
         and values[0], "Invalid process")
    if not active:
        return
    s = dict(zip(COLUMNS, values))
    need(0 < s["main"] <= s["process"] and sum(s[k] for k in trace.PHASES) == s["main"],
         "Exclusive phases do not partition main")
    need(sum(s[k] for k in trace.PHASES[1:7]) == sum(s[k] for k in trace.VIEWS[:4])
         and s["reread"] <= s["buffer"] + s["read"]
         and sum(s[k] for k in trace.VIEWS[5:10]) <= s["match"]
         and s["fontloader_compile"] <= s["compile"], "Invalid subset")
    need(s["n_first"] >= s["n_opened"] and s["n_repeat"] >= s["n_reopened"]
         and s["n_checks"] > 0 and s["n_db_calls"] > 0, "Directory counts")


def validate(data, projects):
    need(set(data) == {"columns", "hashes", "counts", "prefix_delta", "projects"}
         and data["columns"] == list(COLUMNS) and natural(data["prefix_delta"])
         and set(data["hashes"]) == set(DIGESTS) and all(map(checksum, data["hashes"].values()))
         and data["hashes"]["plan"] == corpus.PIN, "Schema or digest")
    c = data["counts"]
    need(set(c) <= COUNTERS and all(map(natural, c.values()))
         and c["main"] == c["caught"] == 1 and c["unicode"] == 4
         and c["searcher"] == c["slot1"] + c["slot2"] and c["file"] == c["chunk"] ==
         c["compile"] + c.get("binary", 0) == c["kpse"] + c["loadfile"] + c["dofile"]
         and c["resolve"] == c["run"] == c["require"] - c["hits"]
         and c["alt"] == c["kpse"] and c["misses"] == c["literal"]
         and c["data"] == c["match"]
         and c["input_bytes"] == c["module_bytes"] + c["data_bytes"] + data["prefix_delta"]
         and c["reread_bytes"] <= c["data_bytes"], "Missing module or bytes")
    need(len(projects) == len(data["projects"]), "Missing project")
    for index, (spec, item) in enumerate(zip(projects, data["projects"])):
        need(spec["id"] == item["id"] and [s["sha256"] for s in spec["steps"][:2]] == item["revisions"],
             "Changed revision or order")
        for wall, *starts in item["controls"]:
            need(1 <= len(starts) <= 5 and all(map(natural, [wall, *starts]))
                 and wall >= sum(starts) and min(starts), "Incomplete control")
        if "stop" in item:
            need(item["id"] == "xiaoshan" and item["stop"] == "warm-overfull"
                 and len(item["controls"]) == 1 and "runs" not in item, "Unexpected exclusion")
            continue
        need(len(item["controls"]) == 3 and len(item["runs"]) == 9 and len(item["pages"]) == 2
             and all(natural(p) and p for p in item["pages"]) and len(item["proofs"]) == 2
             and all(map(checksum, item["proofs"])), "Incomplete schedule")
        order = MODES[::-1] if index % 2 else MODES
        rounds = {}
        for j, (mode, first, edit) in enumerate(item["runs"]):
            need(mode == order[(j//3+j%3) % 3], "Rotation")
            for revision, (wall, diff, *starts) in enumerate((first, edit)):
                need(diff in ("identical", "xref-id-only"), "PDF changed")
                need(1 <= len(starts) <= 5 and rounds.setdefault(revision, len(starts)) == len(starts),
                     "Dropped pass")
                for sample in starts:
                    verify_sample(sample, mode == "on")
                need(natural(wall) and sum(s[0] for s in starts) <= wall, "Wall time")


def measure(runs, revision):
    trials = []
    for offset in (0, 3, 6):
        arms = {row[0]: row[revision+1] for row in runs[offset:offset+3]}
        stock, off, on = (arms[m][0] for m in MODES)
        starts = arms["on"][2:]
        x = dict(zip(COLUMNS, map(sum, zip(*starts))))
        x["repeat"] = x["repeat_failed"] + x["repeat_opened"]
        x["lookup"] = sum(x[k] for k in trace.PHASES[:7])
        x["unicode"] = sum(x[k] for k in trace.VIEWS[5:9])
        obs = dict(stock=stock/1e6, off=off/1e6, on=on/1e6, passes=len(starts),
                   noise=100*max(abs(off-stock)/stock, abs(on-off)/off),
                   coverage=100*(1-x["other"]/x["main"]))
        for k, v in x.items():
            if not k.startswith("n_"):
                obs[k] = v/1e6
                obs[k+"%"] = 100*v/on
        trials.append(obs)
    return {k: median(t[k] for t in trials) for k in trials[0]}


def summarize(data, starts=False):
    projects = corpus.register()["projects"]
    validate(data, projects)
    results = {}
    groups = {spec["id"]: spec["group"] for spec in projects}
    counts = Counter()
    for item in data["projects"]:
        key = item["id"]
        if starts:
            for role, (_, *times) in zip(("warm", "clean-first", "clean-edit"), item["controls"]):
                print(key, role, "process ms", [round(t/1e6, 3) for t in times])
        if "stop" in item:
            print(key, item["stop"], "no comparisons")
            continue
        for j, (mode, first, edit) in enumerate(item["runs"]):
            for label, (_, diff, *samples) in zip(("first", "edit"), (first, edit)):
                counts[diff] += 1
                counts["starts"] += len(samples)
                counts["active"] += len(samples) if mode == "on" else 0
                if starts:
                    for i, sample in enumerate(samples):
                        x = dict(zip(COLUMNS, sample))
                        print(key, j+1, mode, label, i+1, round(x["process"]/1e6, 3),
                              {k: (round(x[k]/1e6, 3), round(100*x[k]/x["process"], 3))
                               for k in ("main", *trace.PHASES, *trace.VIEWS) if k in x})
        results[key] = [measure(item["runs"], i) for i in range(2)]
    print("Matched comparisons", dict(counts))
    for group in ("study", "holdout", "all"):
        rows = [results[k] for k, g in groups.items() if k in results and group in ("all", g)]
        results[group] = [{k: mean(r[i][k] for r in rows) for k in rows[0][i]} for i in range(2)]
    for label, pair in results.items():
        for revision, values in zip(("first", "edit"), pair):
            print(label, revision, "ms and %", {k: round(v, 3) for k, v in values.items()})
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--starts", action="store_true")
    parser.add_argument("--export", nargs=2, metavar=("STUDY", "REVIEW"), type=Path)
    args = parser.parse_args()
    payload = export(args.export) if args.export else json.loads(args.data.read_text())
    summarize(payload, args.starts)
    if args.export:
        need(args.data.resolve().is_relative_to(corpus.ROOT / "out"), "Export under out/")
        with args.data.open("x") as f:
            text = json.dumps(payload, separators=(",", ":")).replace('{"id":', '\n{"id":')
            for mode in MODES:
                text = text.replace('["'+mode+'",', '\n  ["'+mode+'",')
            f.write(text + "\n")
