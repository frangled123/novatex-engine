#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Sanitize isolated results or recompute the checked-in comparison without running TeX."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
from statistics import mean

if __package__:
    from . import lua_trace as trace, review_corpus as corpus, texmf_results as stats, texmf_trees as tree
else:
    import lua_trace as trace
    import review_corpus as corpus
    import texmf_results as stats
    import texmf_trees as tree

need = trace.need
DATA = corpus.PLAN.with_name("texmf.json")
IDS = ("lamport", "region")
DIAG = ("wall", "db_init", "overlay_db", "main", "lookup", "repeat", "compile", "read",
        "match", "unicode", "scripts", "db_n", "exact_n", "fold_n",
        "overlay_exact_n", "overlay_fold_n", "one_n", "two_n", "three_n")


def trial(row):
    need(row["passes"] == len(row["samples"]), "Incomplete passes")
    return [row["ns"], row.get("bytes"), *[[s["ns"], s["rss"], s["tail"]] for s in row["samples"]]]


def reduce_probe(rows):
    compact = []
    baseline = json.loads(DATA.with_name("lua-startup.json").read_text())["hashes"]
    for row in rows:
        mode = row["mode"]
        need(not row["differences"] and row["bytes"] in ("identical", "xref-id-only"), "Probe mismatch")
        item = [row["id"], mode]
        for s in row["samples"]:
            t = s["trace"]
            need(t["structure"] == baseline["structure"], "Probe changed module order")
            fields = dict(zip(trace.PHASES + trace.VIEWS, t["phases"]+t["views"]))
            private = [ns for group, ns, count in t["db"] if group < 3 and count > 0]
            need(len(private) == {"B": 3, "C": 1}.get(mode, 0), "Unexpected ls-R load")
            item.append([s["ns"], t["init"], sum(private), t["total"], sum(t["phases"][:7]),
                         fields["repeat_failed"]+fields["repeat_opened"], fields["compile"],
                         fields["read"], fields["match"], sum(t["views"][5:9]), fields["scripts"],
                         t["paths"][0], *[sum(d[i] for d in t["dirs"]) for i in (1, 2)],
                         *[sum(d[i] for d in t["dirs"][:3]) for i in (1, 2)],
                         *[d[1]+d[2] for d in t["dirs"][:3]]])
        compact.append(item)
    return compact


def verify_selection(rows, index, refs, checks, selected):
    # A hot font database can point straight to a file in the original tree.
    # Require the same logical input inventory, ordered bytes and direct-read
    # counts across the two mirror arms and the merged layout.
    for i, row in enumerate(rows):
        ref = refs[i]
        need(row["resources"] == ref["resources"] and row["raw_resources"] == ref["raw_resources"]
             and row["pages"] == ref["pages"] and row["visual"] == ref["visual"]
             and row["warnings"] == ref["warnings"] and row["generated"] == ref["generated"],
             "Changed reference evidence")
        seq = [s["order"] for s in row["samples"]]
        order = trace.digest([s[:4] for s in seq])
        need(checks.setdefault(str(i), order) == order, "Changed selection or order")
        if row["mode"] in ("R", "B", "C"):
            counts = [s[2:] for s in seq]
            if selected[i] is None:
                selected[i] = counts
            need(selected[i] == counts, "Inconsistent use of original distribution")
        else:
            need(not any(s[-1] for s in seq), "Wrong baseline")
        need(row["role"] == row["mode"] and row["revision"] == ref["revision"] and
             row["block"] == index, "Revision or role")


def export(formal, probe):
    need(formal["finished"] and probe["finished"] and formal["paths"] == probe["paths"]
         and formal["tree"] == probe["tree"], "Not complete")
    data = {k: formal[k] for k in ("plan", "tree", "paths", "bare", "screen")}
    data["cost"] = {k: formal["cost"][k] for k in ("approve", "copy", "verify", "merge", "B", "C")}
    for k in ("B_update", "C_update"):
        data["cost"][k] = probe["maintenance"][k]
    data.update(controls=probe["controls"], columns=list(DIAG), probe=reduce_probe(probe["rows"]),
                projects=[])
    for key, record in formal["results"].items():
        rows = record["rows"]
        item = dict(id=key, revisions=[x["revision"] for x in rows[1:3]])
        data["projects"].append(item)
        if record["blocked"]:
            need(key == "xiaoshan" and len(rows) == 1 and rows[0]["role"] == "warm"
                 and rows[0]["outcome"] == "failed" and "Overfull \\vbox" in rows[0]["reason"]
                 and rows[0]["reason"].endswith("at line 13"), "New failure. Inspect private evidence.")
            item.update(revisions=[rows[0]["revision"]], stop=trial(rows[0]),
                        reason="overfull-vbox-line-13")
            continue
        item.update(refs=[], blocks=[], selected=[None, None])
        checks = {}
        for r in rows:
            need(r["outcome"] == "ok" and not r.get("differences") and not r.get("write_changes"),
                 "Wrong output")
            need(all("trace" not in s for s in r["samples"]), "Probe in formal trial")
            if r["role"] in ("clean", "edit"):
                proof = trace.digest([r[k] for k in ("resources", "raw_resources", "visual",
                                                    "generated", "outputs", "warnings")])
                need(checks.setdefault(r["role"], proof) == proof, "Changed independent reference")
        for batch in range(len(rows)//23):
            group = rows[batch*23:batch*23+23]
            need(all(r["batch"] == batch for r in group)
                 and all(r["mode"] == "A" and r["block"] == "control" for r in group[:3]) and
                 [r["role"] for r in group[:3]] == ["warm", "clean", "edit"], "Batch identity")
            item["refs"].append([trial(r) for r in group[:3]])
            item["pages"] = [r["pages"] for r in group[1:3]]
            for j in range(2):
                block = []
                for m in range(5):
                    a = 3+10*j+2*m
                    first, edit = group[a:a+2]
                    need(first["mode"] == edit["mode"], "Changed arm")
                    verify_selection((first, edit), j, group[1:3], checks, item["selected"])
                    block.append([first["mode"], trial(first), trial(edit)])
                item["blocks"].append(block)
        need(len(rows) == 23*len(item["refs"]), "Partial batch")
        item["checks"] = checks
    return data


def natural(n):
    return type(n) is int and n >= 0


def check_trial(v, control=False):
    wall, diff, *starts = v
    need(natural(wall) and 1 <= len(starts) <= 5 and
         (diff is None if control else diff in ("identical", "xref-id-only")), "Invalid trial")
    for duration, rss, tail in starts:
        need(natural(duration) and duration and natural(rss) and rss and
             (tail is None or natural(tail) and tail <= duration), "Invalid sample")
    need(wall >= sum(s[0] for s in starts) and (not control or len(starts) == 2), "Invalid total")


def check_probe(data):
    need(data["columns"] == list(DIAG), "Diagnostic schema")
    want = [(p, m) for p, sequence in zip(IDS, ("ARBC", "CBRA")) for m in sequence]
    need([(r[0], r[1]) for r in data["probe"]] == want, "Missing or reordered diagnostic")
    for _, mode, *starts in data["probe"]:
        need(len(starts) == 2, "Incomplete diagnostic")
        for v in starts:
            need(len(v) == len(DIAG) and all(map(natural, v)), "Diagnostic field")
            x = dict(zip(DIAG, v))
            need(x["db_init"] >= x["overlay_db"] and bool(x["overlay_db"]) == (mode in ("B", "C"))
                 and x["wall"] >= x["main"]+x["db_init"]
                 and x["main"] >= x["lookup"]+x["read"]+x["match"]+x["compile"]
                 and x["match"] >= x["unicode"]+x["scripts"] and x["lookup"] >= x["repeat"]
                 and x["exact_n"] >= x["overlay_exact_n"] and x["fold_n"] >= x["overlay_fold_n"]
                 and x["one_n"]+x["two_n"]+x["three_n"] == x["overlay_exact_n"]+x["overlay_fold_n"],
                 "Invalid attribution")
    expected = dict(case=["tree", "missing"], exact=["tree"]*2, shadow=["project"]*2,
                    missing=["missing"]*2, created=["project"]*2, stale=["tree", "missing"],
                    refreshed=["tree"]*2, require=["slash+project"]*2)
    need(data["controls"] == expected, "Changed search semantics. Review the controls.")


def validate(data):
    plan = corpus.register()["projects"]
    need(set(data) == {"plan", "tree", "cost", "paths", "bare", "screen", "controls", "columns",
                       "probe", "projects"} and len(data["projects"]) == len(plan)
         and data["plan"] == corpus.PIN and data["tree"] == tree.TREE
         and data["bare"] == "missing-luaotfload-main",
         "Wrong corpus or environment")
    cost = data["cost"]
    need(set(cost) == {"B", "C", "B_update", "C_update", "approve", "merge", "copy", "verify"}
         and all(len(cost[k]) == 2 for k in ("B", "C", "B_update", "C_update"))
         and all(cost[k][1] == cost[k+"_update"][1] for k in ("B", "C"))
         and all(natural(n) and n for k in cost for n in
                 (cost[k] if k[0] in "BC" else [cost[k]])), "Preparation cost")
    need(data["paths"] == dict(A=[111, 44], A2=[111, 44], R=[111, 44], B=[111, 77],
                               C=[100, 55], bare=[89, 44]), "Search path drift")
    check_probe(data)
    blocks = {}
    for index, (p, item) in enumerate(zip(plan, data["projects"])):
        need(item["id"] == p["id"], "Missing or reordered project")
        revs = [s["sha256"] for s in p["steps"][:2]]
        if "stop" in item:
            need(item["id"] == "xiaoshan" and item["revisions"] == revs[:1]
                 and set(item) == {"id", "revisions", "stop", "reason"}
                 and item["reason"] == "overfull-vbox-line-13", "Unexpected exclusion")
            check_trial(item["stop"], True)
            continue
        need(set(item) == {"id", "revisions", "pages", "checks", "refs", "blocks", "selected"}
             and item["id"] != "xiaoshan" and item["revisions"] == revs and len(item["pages"]) == 2 and
             all(natural(n) and n for n in item["pages"]) and set(item["checks"]) ==
             {"clean", "edit", "0", "1"} and all(re.fullmatch("[a-f0-9]{64}", v)
                                                for v in item["checks"].values()), "Revision evidence")
        runs = blocks[item["id"]] = []
        need(len(item["refs"]) in (1, 2) and len(item["blocks"]) == len(item["refs"])*2,
             "Incomplete comparison")
        for controls in item["refs"]:
            need(len(controls) == 3, "Missing clean reference")
            for t in controls:
                check_trial(t, True)
        need(len(item["selected"]) == 2, "Missing per-pass inventory")
        for vector in item["selected"]:
            for inputs, fonts, direct in vector:
                need(all(map(natural, (inputs, fonts, direct))) and inputs >= fonts >= direct,
                     "Invalid input counts")
        for j, block in enumerate(item["blocks"]):
            need([r[0] for r in block] == stats.orders(j//2)[index][j%2], "Wrong order")
            current = {}
            for arm, first, edit in block:
                for i, t in enumerate((first, edit)):
                    check_trial(t)
                    need(len(item["selected"][i]) == len(t)-2, "Dropped pass")
                current[arm] = (first, edit)
            runs.append(current)
    grid = [[{k: [f[0], e[0]] for k, (f, e) in r.items()} for r in runs[:2]] for runs in blocks.values()]
    repeat, evidence = stats.screen(grid, False)
    need(evidence == data["screen"] and all(len(r) == (4 if repeat else 2) for r in blocks.values()),
         "Stopping rule")
    return blocks


def diagnostics(probe, mode):
    groups = [samples for _, m, *samples in probe if m == mode]
    rows = [s for group in groups for s in group]
    result = {k: mean(v)/(1 if k.endswith("_n") else 1e6)
              for k, v in zip(DIAG, zip(*rows))}
    # Only within the instrumented first build. Never divide by pristine times.
    result["percent"] = {
        name: mean(100*sum(s[i] for s in g)/sum(s[0] for s in g) for g in groups)
        for i, name in enumerate(DIAG) if i and not name.endswith("_n")}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--export", type=Path, nargs=2, metavar=("FORMAL", "PROBE"))
    args = parser.parse_args()
    data = (export(*(json.loads(p.read_text()) for p in args.export)) if args.export
            else json.loads(args.data.read_text()))
    blocks = validate(data)
    report = stats.summary(blocks, data["cost"])
    report["diagnostics"] = {m: diagnostics(data["probe"], m) for m in ("A", "R", "B", "C")}
    report["screen"] = data["screen"]
    report["controls"] = data["controls"]
    report["setup"] = data["cost"]
    report["deliveries"] = dict(Counter(t[1] for group in blocks.values() for block in group
                                        for pair in block.values() for t in pair))
    report["pages"] = sum(len(p["blocks"])*len(stats.ARMS)*sum(p["pages"])
                          for p in data["projects"] if "blocks" in p)
    report["projects"] = {key: [[stats.arm_summary({key: runs}, arm, i)["ms"] for arm in stats.ARMS]
                                for i in (0, 1)] for key, runs in blocks.items()}
    print(json.dumps(report, indent=2))
    if args.export:
        need(args.data.resolve().is_relative_to(corpus.ROOT/"out"), "Export under out/")
        raw = json.dumps(data, separators=(",", ":")).replace('{"id":', '\n{"id":')
        for key in stats.ARMS:
            raw = raw.replace('["'+key+'",', '\n  ["'+key+'",')
        with args.data.open("x") as stream:
            stream.write(raw+"\n")


if __name__ == "__main__":
    main()
