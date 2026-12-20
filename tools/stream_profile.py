#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Stock only. Sampling, luaotfload tracing and separate CLI observations."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from time import monotonic_ns

if __package__:
    from . import arena_profile as pc, bench_edits, measure25 as study
else:
    import arena_profile as pc
    import bench_edits
    import measure25 as study

v, need = pc.v, pc.need


def run(args):
    out = pc.old.native.destination(args.output)
    binary = pc.diagnostic(args.twins.resolve(), out)
    probe = args.probe.resolve()/"diagnostic"
    data = dict(sampler=pc.old.native.sha(binary), lua=pc.old.native.sha(probe), cases={})
    with v.lab.lab(args, out) as (work, setup, trees):
        data.update(stock=pc.old.native.sha(setup["stock"]), trees=trees.indexes, format=setup["format"])
        if args.prefix:
            saved = json.loads(args.prefix.read_text())
            need(all(saved[k] == val for k, val in data.items() if k != "cases"),
                 "Changed diagnostic build")
            data["cases"].update(saved["cases"])
        for key, _, entry, steps, _ in study.audit.versions(args):
            if key not in study.SETS["main"]:
                continue
            live, files = work/"current", steps[0][1]
            if key in data["cases"]:
                need(data["cases"][key]["revision"] == v.g.corpus.revision(files), "Changed source")
                continue
            warm, initial = v.measure(setup, trees, live, entry, files)
            v.lab.reset(live)
            ref, stock = v.measure(setup, trees, live, entry, files)
            v.g.check_warmup(warm, ref)
            v.lab.reset(live)
            info = data["cases"][key] = dict(revision=stock["revision"], pdf=stock["pdf_sha256"],
                                             pages=stock["pages"], passes=stock["passes"])

            def changed(r):
                keys = ("write_order", "raw_resources", "visual", "pages", "generated", "warnings",
                        "outputs", "pdf_sha256", "passes")
                diff = [k for k in keys if r[k] != stock[k]]
                if [s["order"] for s in r["samples"]] != [s["order"] for s in stock["samples"]]:
                    diff.append("read_order")
                return diff

            info["warmup_changes"] = changed(initial)
            print(key, "warmup", info["warmup_changes"], flush=True)
            for tag, exe, parse in (("pc", binary, lambda raw, _: pc.decode(binary, raw)),
                                    ("lua", probe, pc.lua_trace.account)):
                row = dict(mode="B", write_order=[])
                v.study.trial(dict(setup, decode=parse), trees, live, dict(entry=entry), files,
                              row, ref, (exe, {}))
                need(row["bytes"] == "identical" and v.common.check.evidence(row) == stock["evidence"]
                     and row["passes"] == stock["passes"], f"Diagnostic drift {key} {tag} {changed(row)}")
                info[tag] = [s["trace"] for s in row["samples"]]
                v.lab.reset(live)
            print(key, stock["passes"], flush=True)
            study.study.save(out/"profile.json", data)
    need(set(data["cases"]) == set(study.SETS["main"]), "Incomplete diagnostic")


def preview(root):
    """Measure the existing two publications without changing its verification policy."""
    out = pc.old.native.destination(root)
    cli = Path(__file__).with_name("novatex_cli.py")
    result = []
    with tempfile.TemporaryDirectory(dir=out) as d:
        project, dest = Path(d)/"source", Path(d)/"published"
        project.mkdir()
        for edit, files, _ in bench_edits.history():
            for name, data in files.items():
                (project/name).write_bytes(data)
            start = monotonic_ns()
            run = subprocess.run([sys.executable, cli, project/"main.tex", "--output", dest,
                                  "--preview", "--audit"], capture_output=True, check=True, timeout=300)
            wall = monotonic_ns()-start
            draft, = [json.loads(s) for s in run.stderr.splitlines() if s.startswith(b"{")]
            final = json.loads(run.stdout)
            need(draft["status"] == "unverified" and not draft["verified"] and final["verified"]
                 and draft["revision"] == final["revision"] and draft["pages"] == final["pages"]
                 and 0 < draft["elapsed_ms"] == final["preview_ms"] < final["elapsed_ms"] < wall/1e6,
                 "Wrong publication order")
            row = dict(edit=edit, revision=final["revision"], pages=final["pages"], wall_ns=wall,
                       calls=final["calls"])
            for label, record in (("draft", draft), ("verified", final)):
                need(pc.old.native.sha(dest/record["output"]) == record["sha256"], "Unpublished result")
                row[label] = {k: record[k] for k in ("sha256", "elapsed_ms", "inspect_ms", "publish_ms")}
            result.append(row)
            print(edit, draft["elapsed_ms"], final["elapsed_ms"], flush=True)
            study.study.save(out/"cli.json", result)


def summarize(data):
    """Exclusive leaf counts. Phase timers from the other run must never be added to these."""
    need(set(data["cases"]) == set(study.SETS["main"]), "Changed panel")
    report = {}
    for key, case in data["cases"].items():
        need(len(case["pc"]) == len(case["lua"]) == case["passes"] > 0, "Missing trace")
        counters = report[key] = Counter()
        for record, lua in zip(case["pc"], case["lua"]):
            all_pc, pre = Counter(record["total"]), Counter(record["pre"])
            need(0 < sum(all_pc.values()) == record["samples"] and
                 0 <= sum(pre.values()) == record["first_page"] and pre <= all_pc and
                 all(type(x) is int and x > 0 for x in (*pre.values(), *all_pc.values())),
                 "Unbalanced CPU samples")
            for region, hist in (("all", all_pc), ("before_first_ship", pre)):
                counters[region] += sum(hist.values())
                for label, names in (("read", ("get_next", "get_token")),
                                     ("macro", ("macro_call",)),
                                     ("expansion", ("get_x_token", "expand", "x_token")),
                                     ("dispatch", ("main_control",)),
                                     ("list", ("get_avail", "flush_list", "delete_token_ref",
                                               "begin_token_list", "end_token_list")),
                                     ("inflate", ("inflate", "inflate_fast", "inflate_table", "gz_read")),
                                     ("lua_vm", ("luaV_execute",)), ("unknown", ("??",))):
                    counters[region+"_"+label] += sum(hist[n] for n in names)
            need(sum(lua["phases"]) == lua["total"] > 0, "Wrong Lua budget")
            counters["luaotfload_ns"] += lua["total"]
            counters.update(dict(zip(pc.lua_trace.PHASES, lua["phases"], strict=True)))
    return dict(projects=report, total=dict(sum(report.values(), Counter())))


if __name__ == "__main__" and sys.argv[1:2] == ["review"]:
    print(json.dumps(summarize(json.loads(Path(sys.argv[2]).read_text()))))
elif __name__ == "__main__" and sys.argv[1:2] == ["preview"]:
    p = argparse.ArgumentParser()
    p.add_argument("output", type=Path)
    preview(p.parse_args(sys.argv[2:]).output)
elif __name__ == "__main__":
    p = v.lab.arguments()
    p.add_argument("--prefix", type=Path)
    for name in ("ams", "manuals", "pictures", "guides"):
        p.add_argument("--"+name, type=Path, required=True)
    run(p.parse_args())
