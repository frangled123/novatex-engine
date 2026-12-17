#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Validate the compact observations and reconstruct project-weighted paired results."""

import argparse
from collections import Counter
import itertools
import json
from pathlib import Path
import random
import re
from statistics import median

if __package__:
    from . import build_fmt_restore as build
    from . import review_corpus as corpus, texmf_results as stats, texmf_trees as tree
else:
    import build_fmt_restore as build
    import review_corpus as corpus
    import texmf_results as stats
    import texmf_trees as tree

need = tree.need
DATA = corpus.PLAN.with_name("fmt-restore.json")
LONG = "c29dae0729f76c9c7c42d8a549c97249ee5452f4eeb5952951dc32bbf7ba1b20"
SETTINGS = {"stock": None, "off": "0", "on": "1"}
PHASES = ("first", "unchanged", "edit")


def orders(index):
    sequences = list(itertools.permutations(SETTINGS))
    random.Random(160066+index).shuffle(sequences)
    return sequences


def checksum(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def check_gate(report):
    need(report["finished"] is True and report["tree"] == tree.TREE and report["plan"] == corpus.PIN and
         report["paths"] == [111, 77], "Incomplete controls or wrong baseline")
    stamp = report["build"]
    need(set(stamp) == {"inputs", "binaries"} and
         set(stamp["inputs"]) == {"reference", "format", "builder", build.PATCH, *build.FILES} and
         set(stamp["binaries"]) == {"candidate", "audit-stock", "audit-test", "clock-stock", "clock-test"}
         and all(checksum(h) for part in stamp.values() for h in part.values()), "Build identity")
    need(set(report["semantics"]) == {"macros", "error", "callbacks", "writes"}, "Missing controls")
    audit = report["audit"]
    need(set(audit) == {"controls", "failures", "trees", "state", "stream"} and
         all(checksum(h) for h in [audit["state"], audit["stream"], *report["semantics"].values()]),
         "Diagnostic evidence")
    need(audit["failures"] == dict.fromkeys(("magic-stock", "magic-on", "magic-off", "scalar-on",
                                            "leaf-on", "second-on", "late-on"), 1), "Missing failure")
    need([row[0] for row in report["clock"]] == [arm for order in orders(0) for arm in order]
         and all(0 < tables <= total for _, total, tables in report["clock"]), "Diagnostic sequence")
    control = audit["controls"]
    need(set(control) == {"stock", "off", "on", "default", "unknown"} and
         all(set(row) == {"reasons", "calls", "counts"} for row in control.values()), "Wrong controls")
    base, active = control["stock"], control["on"]
    need(not base["reasons"] and not active["reasons"] and base == control["off"] == control["default"]
         and control["unknown"] == dict(base, reasons=["NovaTeX format fallback unknown-setting"]),
         "Fallback or default differs")
    leaves = words = end = 0
    for name, start, stop, width, rows, first in audit["trees"]:
        need(re.fullmatch("[a-z]+", name) and end <= start < stop <= base["counts"][0] and width in (1, 2)
             and 0 <= rows <= 128*128 and (start < first < stop if rows else first == 0),
             "Wrong table boundaries")
        end = stop
        leaves += rows
        words += rows*128*width
    for name, counts in base["calls"].items():
        need(re.fullmatch("[a-z_]+", name) and len(counts) == 3 and 0 <= counts[1] <= counts[0] <= counts[2],
             "Invalid call site")
    calls, small, size = map(sum, zip(*base["calls"].values()))
    need(len(audit["trees"]) == 21 and calls == 1235926 and small <= calls
         and base["counts"] == [size, calls, calls, 2*size], "Unaccounted input")
    expected = base["calls"].copy()
    expected["undump_sa_tree"] = [x-d for x, d in zip(expected["undump_sa_tree"],
                                                      (words, words, words*4))]
    need(words and active["calls"] == expected and active["counts"] ==
         [size, calls-words+leaves, calls-words, 2*(size-words*4)], "Changed non-leaf work")


def evidence(row):
    """Include every pass, duplicate opens and ordered writable closes."""
    return tree.lua_trace.digest([row["write_order"], [s["order"] for s in row["samples"]],
                                  row["raw_resources"], row["visual"], row["pages"],
                                  row["generated"], row["warnings"], row["outputs"]])


def compact(row):
    need(row["passes"] == len(row["samples"]) and not row.get("write_changes")
         and not row.get("differences") and all("trace" not in s for s in row["samples"]),
         "Ineligible result")
    return [row["ns"], row.get("bytes"), *[[s[k] for k in ("ns", "rss", "tail")] for s in row["samples"]]]


def extract(gate, study):
    check_gate(gate)
    need(study["finished"] and all(study[k] == gate[k] for k in ("plan", "tree", "paths", "build")),
         "Not the verified experiment")
    data = dict(gate, projects=[])
    for project in study["projects"]:
        key, rows = project["id"], project["rows"]
        item = dict(id=key)
        data["projects"].append(item)
        if key == "xiaoshan":
            row, = rows
            need(row["arm"] == "stock" and row["phase"] == "warm" and row["status"] == "failed"
                 and "Overfull \\vbox" in row["reason"] and row["reason"].endswith("at line 13"),
                 "Unexpected exclusion")
            item.update(stop=compact(row), reason="overfull-vbox-line-13", revisions=[row["revision"]])
            continue
        phases = PHASES[:2] if key == "long" else PHASES
        size = len(phases)
        refs = rows[:size]
        need([r["phase"] for r in refs] == ["warm", "first", "edit"][:size] and
             all(r["arm"] == "stock" and r["block"] == -1 for r in refs)
             and all(r["status"] == "ok" and r["mode"] == "B" for r in rows), "Missing control")
        item.update(refs=list(map(compact, refs)), pages=[r["pages"] for r in refs[1:]],
                    revisions=[r["revision"] for r in refs[1:]], checks={}, blocks=[])
        need(refs[0]["revision"] == refs[1]["revision"], "Warmup revision")
        need(all(r["evidence"] == evidence(r) for r in refs), "Control evidence")
        item["checks"]["first"] = refs[1]["evidence"]
        todo = iter(rows[size:])
        for j in range(6):
            block = []
            for _ in SETTINGS:
                seq = [next(todo) for phase in phases]
                arm = seq[0]["arm"]
                for phase, r in zip(phases, seq):
                    ref = refs[-1] if phase == "edit" else refs[1]
                    need((r["phase"], r["block"], r["arm"]) == (phase, j, arm)
                         and all(r[k] == ref[k] for k in ("revision", "pages", "visual", "generated",
                                                          "warnings", "raw_resources", "resources")),
                         "Different inputs or delivery")
                    current = evidence(r)
                    need(r["write_order"] and item["checks"].setdefault(phase, current)
                         == current == r["evidence"], "Changed reads, writes or passes")
                block.append([arm, *map(compact, seq)])
            item["blocks"].append(block)
        need(next(todo, None) is None, "Unassigned measurements")
    return data


def check_run(row, control=False):
    wall, kind, *starts = row
    need(type(wall) is int and 1 <= len(starts) <= 5 and
         (kind is None if control else kind in ("identical", "xref-id-only")), "Bad delivery")
    for ns, rss, tail in starts:
        need(type(ns) is int and ns > 0 and type(rss) is int and rss > 0
             and (tail is None or type(tail) is int and 0 <= tail <= ns), "Bad child sample")
    need(wall >= sum(s[0] for s in starts), "Incomplete wall time")


def validate(data):
    check_gate(data)
    need(set(data) == {"plan", "tree", "build", "finished", "paths", "audit", "clock",
                       "semantics", "projects"}, "Unexpected public field")
    baseline = json.loads(DATA.with_name("lua-startup.json").read_text())["hashes"]
    inputs, binaries = data["build"]["inputs"], data["build"]["binaries"]
    need(all(baseline[k] == inputs[k] for k in ("format", "reference"))
         and baseline["reference"] not in binaries.values() and len(set(binaries.values())) == len(binaries),
         "Changed baseline or mixed probes")
    need(inputs["builder"] == build.native.sha(Path(build.__file__)) and
         all(inputs[f] == build.native.sha(build.ROOT/f) for f in (build.PATCH, *build.FILES)),
         "Different experiment sources")
    plan = [(p["id"], [s["sha256"] for s in p["steps"][:2]]) for p in corpus.register()["projects"]]
    plan.append(("long", [LONG]))
    need([p["id"] for p in data["projects"]] == [k for k, _ in plan], "Missing or reordered manuscript")
    blocks = {}
    for i, ((key, expected), p) in enumerate(zip(plan, data["projects"])):
        if key == "xiaoshan":
            need(set(p) == {"id", "reason", "revisions", "stop"} and p["revisions"] == expected[:1]
                 and p["reason"] == "overfull-vbox-line-13", "Lost failure")
            check_run(p["stop"], True)
            continue
        phases = PHASES[:2] if key == "long" else PHASES
        need(set(p) == {"id", "checks", "refs", "blocks", "pages", "revisions"}
             and p["revisions"] == expected and len(p["pages"]) == len(expected)
             and all(type(n) is int and n > 0 for n in p["pages"])
             and (key != "long" or p["pages"] == [24])
             and set(p["checks"]) == set(phases) and all(checksum(h) for h in p["checks"].values()),
             "Revision or evidence")
        need(len(p["blocks"]) == 6 and len(p["refs"]) == len(phases), "Missing run")
        for ref in p["refs"]:
            check_run(ref, True)
        passes = {}
        blocks[key] = []
        for seq, block in zip(orders(i), p["blocks"]):
            need(tuple(row[0] for row in block) == seq, "Changed rotation")
            values = {}
            for arm, *measurements in block:
                need(len(measurements) == len(phases), "Missing revision")
                for phase, row in zip(phases, measurements):
                    check_run(row)
                    need(passes.setdefault(phase, len(row)) == len(row), "Missing pass")
                values[arm] = measurements
            blocks[key].append(values)
    return blocks


def paired(rows, a, b, phase):
    """One manuscript. Keep absolute and relative slow cases even if medians improve."""
    def peak(row):
        return max(s[1] for s in row[2:])

    pairs = [(row[a][phase], row[b][phase]) for row in rows]
    ms = [(x[0]-y[0])/1e6 for x, y in pairs]
    percents = [100*(x[0]-y[0])/x[0] for x, y in pairs]
    return dict(ms=median(ms), percent=median(percents), abs_percent=median(map(abs, percents)),
                delta_rss_kib=median(peak(y)-peak(x) for x, y in pairs), worst_ms=min(ms),
                worst_percent=min(percents), slower=sum(v < 0 for v in ms))


def summarize(data):
    blocks = validate(data)
    long = {"long": blocks.pop("long")}
    result = {}
    for group, runs in (("general", blocks), ("long", long)):
        results = result[group] = {}
        for i, phase in enumerate(PHASES[:2] if group == "long" else PHASES):
            arms = {k: stats.arm_summary(runs, k, i) for k in SETTINGS}
            pairs = {a+"-"+b: stats.comparison(runs, a, b, i)
                     for a, b in (("stock", "on"), ("off", "on"), ("stock", "off"))}
            if group == "long":
                for pair in pairs.values():
                    del pair["ci"], pair["percent_ci"]
            projects = {key: {k: paired(rows, *k.split("-"), i) for k in pairs}
                        for key, rows in runs.items()}
            results[phase] = dict(arms=arms, pairs=pairs, projects=projects)
    result["diagnostic_ms"] = {arm: [median(row[i] for row in data["clock"] if row[0] == arm)/1e6
                                    for i in (1, 2)] for arm in SETTINGS}
    result["counts"] = {k: row["counts"] for k, row in data["audit"]["controls"].items()}
    result["deliveries"] = dict(Counter(row[1] for runs in [*blocks.values(), *long.values()]
                                        for r in runs for seq in r.values() for row in seq))
    result["pages"] = sum((sum(p["pages"])+p["pages"][0])*18 for p in data["projects"] if "blocks" in p)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--export", type=Path, nargs=2, metavar=("CONTROLS", "STUDY"))
    args = parser.parse_args()
    data = (extract(*(json.loads(p.read_text()) for p in args.export)) if args.export
            else json.loads(args.data.read_text()))
    print(json.dumps(summarize(data), indent=2))
    if args.export:
        need(args.data.resolve().is_relative_to(corpus.ROOT/"out"), "Export below out/")
        raw = json.dumps(data, separators=(",", ":")).replace('{"id":', '\n{"id":')
        for arm in SETTINGS:
            raw = raw.replace('["'+arm+'",', '\n  ["'+arm+'",')
        with args.data.open("x") as stream:
            stream.write(raw+"\n")


if __name__ == "__main__":
    main()
