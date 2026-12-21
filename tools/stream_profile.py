#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Stock only. Sampling, luaotfload tracing and separate CLI observations."""
import argparse
from collections import Counter
from functools import cache
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from time import monotonic_ns

if __package__:
    from . import arena_profile as pc, bench_edits, final25
else:
    import arena_profile as pc
    import bench_edits
    import final25

v, need, study = pc.v, pc.need, final25.bench
source, trace = final25.study.source, pc.lua_trace
PANEL = study.SETS["main"]
FROZEN = "7b9563289bec62ce981601a52402e0cddc223050035cb32f395637bf42d38834"
SAMPLER = "639f7f117d27ed95fe8a37fc58a93de219dea205210b4598cabb74c162014c91"
STARTUP = "4587a9cca1edd52f9da8e152681178b1fe63bda8239c5aa92519484d1b1b0a4d"


@cache
def registration():
    """Independent controls. No elapsed times or sampled histograms are pinned here."""
    builds = final25.check.frozen_record()
    lua = source.read(source.DATA/"lua-startup.json", STARTUP)
    audit = final25.read(source.DATA/"round25/audit25.json", "audit", False)["cases"]
    identity = dict(stock=builds["builds"]["stock"], format=builds["format"], trees=builds["trees"],
                    sampler=SAMPLER, lua=lua["hashes"]["diagnostic"])
    subjects = {}
    for key in PANEL:
        # First revision, first clean control, one ordered read receipt per pass.
        case = audit[key]
        _, revision, pages = case["audit"][0][:3]
        clean = case["controls"][0][1]
        subjects[key] = (revision, pages, len(clean[2]))
    return identity, subjects, lua["hashes"]["structure"], lua["counts"]


def check_pc(row):
    clocks = ("cpu_ns", "format_ns", "kpse_ns", "fonts_ns")
    counts = ("lookups", "loads", "samples", "first_page")
    need(isinstance(row, dict) and set(row) == {*clocks, *counts, "pre", "total"} and
         all(final25.proof.natural(row[k]) for k in clocks + counts) and
         min(row["cpu_ns"], row["format_ns"], row["kpse_ns"], row["lookups"]) > 0 and
         bool(row["loads"]) == bool(row["fonts_ns"]) and 0 < row["samples"] < 65536,
         "Invalid PC clock or count")
    # The wrapped monotonic intervals can overlap. They do not partition process CPU time.
    for region, size in (("pre", "first_page"), ("total", "samples")):
        hist = row[region]
        need(isinstance(hist, dict) and all(isinstance(name, str) and name.strip() and
             type(n) is int and n > 0 for name, n in hist.items()) and sum(hist.values()) == row[size],
             "Unbalanced CPU samples")
    need(Counter(row["pre"]) <= Counter(row["total"]), "Invalid pre-ship subset")


def check_lua(row):
    _, _, structure, counts = registration()
    need(isinstance(row, dict) and set(row) == {"total", "phases", "views", "paths", "counts", "structure"}
         and row["structure"] == structure and row["counts"] == counts
         and all(map(final25.proof.natural, row["counts"].values())), "Changed Lua startup work")
    for key, fields in (("phases", trace.PHASES), ("views", trace.VIEWS), ("paths", trace.PATH_COUNTS)):
        values = row[key]
        need(isinstance(values, list) and len(values) == len(fields) and
             all(map(final25.proof.natural, values)), "Invalid Lua "+key)
    phases, views = row["phases"], row["views"]
    need(type(row["total"]) is int and sum(phases) == row["total"] > 0, "Wrong Lua budget")
    # Views overlap the exclusive phases. Neither views nor directory counts add to total.
    ns = dict(zip(trace.PHASES, phases))
    need(sum(views[:4]) == sum(phases[1:7]) and views[4] <= ns["buffer"] + ns["read"]
         and sum(views[5:10]) <= ns["match"] and views[10] <= ns["compile"], "Invalid Lua subsets")
    calls, checks, first, repeat, opened, reopened, _, _ = row["paths"]
    need(calls and checks == first + repeat > 0 and opened <= first and reopened <= repeat,
         "Invalid directory counts")


def observations(cases):
    for key, case in cases.items():
        yield case["pdf"], (key, "pdf")
        for tag in ("pc", "lua"):
            for number, row in enumerate(case[tag], 1):
                yield trace.digest(row), (key, tag, number)


@cache
def frozen_origins():
    # A new measurement need not match any old digest. An exact copy of an
    # existing observation, however, cannot be moved to another project or pass.
    reference = source.read(source.DATA/"round30/profile.json", FROZEN)
    return dict(observations(reference["cases"]))


def validate(data, *, partial=False):
    identity, subjects, _, _ = registration()
    need(isinstance(data, dict) and set(data) == {*identity, "cases"} and
         all(data[k] == value for k, value in identity.items()), "Changed diagnostic build")
    cases = data["cases"]
    need(isinstance(cases, dict) and cases and set(cases) == set(PANEL[:len(cases)] if partial else PANEL),
         "Changed diagnostic panel")
    fields = {"revision", "pdf", "pages", "passes", "pc", "lua"}
    allowed = ("write_order", "raw_resources", "pdf_sha256", "read_order")
    for key, case in cases.items():
        need(isinstance(case, dict) and (set(case) == fields | {"warmup_changes"} or
             key in PANEL[:6] and set(case) == fields), "Missing or unknown fields for "+key)
        need((case["revision"], case["pages"], case["passes"]) == subjects[key] and
             type(case["pages"]) is int and type(case["passes"]) is int and
             final25.proof.sha(case["pdf"]) and case["pdf"] != "0"*64, "Wrong stock result for "+key)
        changes = case.get("warmup_changes", [])
        need(isinstance(changes, list) and changes == [k for k in allowed if k in changes],
             "Invalid warmup changes")
        for tag, check in (("pc", check_pc), ("lua", check_lua)):
            rows = case[tag]
            need(isinstance(rows, list) and len(rows) == case["passes"], "Missing "+tag+" trace for "+key)
            for row in rows:
                check(row)
    seen, origins = set(), frozen_origins()
    for digest, slot in observations(cases):
        need(digest not in seen and origins.get(digest, slot) == slot, f"Misplaced or duplicate result {slot}")
        seen.add(digest)


def read_prefix(path):
    data = final25.check.read(path)
    validate(data, partial=True)
    return data["cases"]


def save_profile(out, data, *, partial=False):
    validate(data, partial=partial)
    study.study.save(out/"profile.json", data)


def run(args):
    cases = read_prefix(args.prefix) if args.prefix else {}
    out = pc.old.native.destination(args.output)
    binary = pc.diagnostic(args.twins.resolve(), out)
    probe = args.probe.resolve()/"diagnostic"
    identity, subjects, _, _ = registration()
    data = dict(sampler=pc.old.native.sha(binary), lua=pc.old.native.sha(probe))
    with v.lab.lab(args, out) as (work, setup, trees):
        data.update(stock=pc.old.native.sha(setup["stock"]), trees=trees.indexes, format=setup["format"])
        need(data == identity, "Changed diagnostic build")
        data["cases"] = cases
        visited = set()
        for key, _, entry, steps, _ in study.audit.versions(args):
            if key not in PANEL:
                continue
            live, files = work/"current", steps[0][1]
            need(key not in visited and v.g.corpus.revision(files) == subjects[key][0], "Changed source "+key)
            visited.add(key)
            if key in cases:
                continue
            warm, initial = v.measure(setup, trees, live, entry, files)
            v.lab.reset(live)
            ref, stock = v.measure(setup, trees, live, entry, files)
            v.g.check_warmup(warm, ref)
            v.lab.reset(live)
            info = dict(revision=stock["revision"], pdf=stock["pdf_sha256"],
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
            cases[key] = info
            if len(cases) < len(PANEL):
                save_profile(out, data, partial=True)
            print(key, stock["passes"], flush=True)
        need(visited == set(PANEL), "Incomplete source panel")
    # Publish the complete group only after the lab has rechecked its trees.
    save_profile(out, data)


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
    validate(data)
    report = {}
    for key, case in data["cases"].items():
        counters = report[key] = Counter()
        for record, lua in zip(case["pc"], case["lua"]):
            all_pc, pre = Counter(record["total"]), Counter(record["pre"])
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
            counters["luaotfload_ns"] += lua["total"]
            counters.update(dict(zip(trace.PHASES, lua["phases"], strict=True)))
    return dict(projects=report, total=dict(sum(report.values(), Counter())))


def review(path, *, trial=False):
    if trial:
        return summarize(final25.check.read(path))
    try:
        data = source.read(path, FROZEN)
    except RuntimeError as exc:
        raise ValueError("Frozen profile digest mismatch. Use --trial for a new run.") from exc
    return summarize(data)


if __name__ == "__main__" and sys.argv[1:2] == ["review"]:
    p = argparse.ArgumentParser(prog=sys.argv[0]+" review", allow_abbrev=False)
    p.add_argument("profile", type=Path)
    p.add_argument("--trial", action="store_true", help="Review a new run without the frozen file digest")
    args = p.parse_args(sys.argv[2:])
    try:
        print(json.dumps(review(args.profile, trial=args.trial)))
    except (OSError, RuntimeError, ValueError) as exc:
        p.error(str(exc))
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
