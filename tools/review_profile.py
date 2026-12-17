#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Local attribution on the same two revisions, with independent diagnostic processes."""

import argparse
import json
from pathlib import Path
import re
import statistics
import tempfile
import time
from unittest.mock import patch

if __package__:
    from . import check_startup, profile_engine, review_tenkana as review
else:
    import check_startup
    import profile_engine
    import review_tenkana as review

bp, bench, require = review.bp, review.bench, review.require
MODES = ("reference", "off", "on")
BUCKETS = {
    "startup": ("lua_initialize",),
    "format": ("load_fmt_file",),
    "files": ("start_input",),
    "font_definition": ("tex_def_font",),
    "macro": ("macro_call",),
    "lua": ("luatokencall", "luacall", "luafunctioncall", "do_run_callback"),
    "break": ("line_break",),
    "pdf": ("ship_out", "wrapup_backend"),
    "control": ("main_control",),
}


def breakdown(row):
    """Partition the observed converged wall once. Boundaries and reruns overlap it."""
    traces = [p["profile"] for p in row["processes"]]
    keys = [k for group in BUCKETS.values() for k in group]
    require(all(sorted(keys) == sorted(p["functions"]) for p in traces), "Changed counter set")
    ms = {name: sum(p["functions"][k]["self_ns"] for p in traces for k in group)/1e6
          for name, group in BUCKETS.items()}
    traced = sum(p["elapsed_ns"] for p in traces)/1e6
    ms["unattributed"] = traced - sum(ms.values())
    ms["outside"] = row["ms"] - traced
    require(min(ms.values()) >= -0.001 and row["ms"] > 0, "Inconsistent trace durations")
    preamble = sum(p["document_ns"] - p["functions"]["main_control"]["first_ns"]
                   for p in traces)/1e6
    return dict(exclusive_ms=ms, preamble_ms=preamble, rerun_ms=sum(row["passes_ms"][1:]),
                fraction={k: v/row["ms"] for k, v in ms.items()})


def instrument(files):
    """Use the existing font and symbol hooks only in a staged, separately checked copy."""
    src = files["main.tex"]
    original = (check_startup.FIXTURE / "probe.lua").read_text()
    # gettimeofday provides wall time on the fixed LuaHBTeX. Keep all passes.
    probe = (original.replace("os.clock()", "os.gettimeofday()")
             .replace('"main.startup", "w"', '"main.startup", "a"')
             .replace('"formula"}', '"formula","class","mathpkg","setmath","begin_doc"}'))
    require(src.count(br"\documentclass") == 1 and src.count(br"\setmathfont") == 1,
            "Unexpected math fixture")
    init = br'\directlua{novaprobe=dofile("probe.lua");luaotfload.log.set_loglevel(3)}'
    hooks = [br'\AddToHook{package/unicode-math/' + phase + br'}{\directlua{novaprobe.' +
             action + br'("mathpkg")}}' for phase, action in ((b"before", b"begin"), (b"after", b"finish"))]
    edits = []
    for key, prefix in [(b"class", br"\documentclass"), (b"setmath", br"\setmathfont"),
                        (b"begin_doc", br"\begin{document}")]:
        anchor, = [line for line in src.splitlines() if line.startswith(prefix)]
        intro = {b"class": [init, *hooks], b"setmath": [br"\input{symbols.tex}"]}.get(key, [])
        edits.append((anchor, b"\n".join([*intro, br'\directlua{novaprobe.begin("' + key + br'")}',
                                         anchor, br'\directlua{novaprobe.finish("' + key + br'")}'])))
    edits.append((br"\end{document}", br"\directlua{novaprobe.report()}\end{document}"))
    return {**files, "main.tex": check_startup.changed(src, edits), "probe.lua": probe.encode(),
            "symbols.tex": (check_startup.FIXTURE / "symbols.tex").read_bytes()}


def read_probe(folder, passes, outputs):
    events = {}
    for line in (folder / "main.startup").read_text().splitlines():
        name, calls, elapsed = line.split()
        require(calls.isdecimal() and elapsed.isdecimal(), "Invalid probe duration")
        events.setdefault(name, []).append((int(calls), int(elapsed)/1000))
    require(all(len(v) == passes for v in events.values()) and
            all(all(n == 1 for n, _ in events[k]) for k in ("class", "mathpkg", "setmath", "begin_doc"))
            and all(n for n, _ in events["symbols"]), "Missing Lua observation")
    # luaotfload's load_names timer goes to the terminal only (rounded milliseconds).
    index = [list(map(int, re.findall(rb"Loading took (\d+) ms\.", output))) for output in outputs]
    require(len(index) == passes and all(len(t) == 1 for t in index), "Missing font index timer")
    return dict(events=events, ms={k: sum(t for _, t in v) for k, v in events.items()},
                index_ms=[t[0] for t in index])


def observed_build(launcher, folder, files):
    outputs = []
    invoke = bench.run

    def capture(*args, **kwargs):
        output = invoke(*args, **kwargs)
        outputs.append(output)
        return output

    (folder / "main.startup").unlink(missing_ok=True)
    with patch.object(bench, "run", capture):
        row, pdf = bp.ed.original(launcher, folder, files)
    row["probe"] = read_probe(folder, row["passes"], outputs)
    del row["generated"]["main.startup"]
    return row, pdf


def trial(case, order, launchers, fmt, entry, root):
    plan = dict(review.history(case, 1))
    edit = {"echo": "main", "book": "tail", "holdout": "early"}[case]
    if case == "holdout":
        # Retain the original preamble for a body-only edit in this two-revision probe.
        plan["early"] = {k: (value if value != plan["preamble"][k] else plan["first"][k])
                         for k, value in plan["early"].items()}
        require(plan["early"]["main.tex"].split(br"\begin{document}")[0] ==
                plan["first"]["main.tex"].split(br"\begin{document}")[0], "Preamble changed")
    for label in ("first", edit):
        files = plan[label]
        builds, paths = {}, {}
        item = dict(label=label, builds=builds, **review.identify(files))
        entry["steps"].append(item)
        for mode in (*order, "clean"):
            folder = root / (mode + label if mode == "clean" else mode)
            staged = instrument(files) if mode == "probe" else files
            bp.st.stage(folder, staged)
            if mode == "probe":
                row, pdf = observed_build(launchers["reference"], folder, staged)
            else:
                row, pdf = bp.ed.original(launchers.get(mode, launchers["reference"]), folder, staged)
            builds[mode], paths[mode] = row, pdf
            row["resources"] = review.resources(folder, fmt)
        start = time.monotonic()
        diff = bp.compare(builds, paths, reference="clean")
        item.update(differences=diff, audit_ms=bp.ed.elapsed(start))
        ref = builds["clean"]
        for mode, row in builds.items():
            profile_engine.check_sample(dict(row, pages=range(row["pages"])), mode == "on")
            require(row["resources"] == ref["resources"] and (
                        mode == "clean" or row["passes"] == builds["reference"]["passes"]),
                    "Profile changed resources or pass count")
            row["bytes"] = review.layout.byte_difference(paths["clean"].read_bytes(), paths[mode].read_bytes())
        require(not any(diff.values()), f"Diagnostic output changed: {diff}")
        item.update(breakdown(builds["on"]))
        print(case, label, [(k, round(b["ms"])) for k, b in builds.items()], flush=True)
    before, after = entry["steps"]
    require(before["builds"]["reference"]["visual_sha256"] != after["builds"]["reference"]["visual_sha256"],
            "Unobservable edit")


def summarize(steps):
    def median(values):
        return round(statistics.median(values), 3)

    result = {}
    for mode in steps[0]["builds"]:
        result[mode] = median(s["builds"][mode]["ms"] for s in steps)
    result["exclusive_pct"] = {k: median(s["fraction"][k]*100 for s in steps)
                               for k in steps[0]["fraction"]}
    for key in ("preamble_ms", "rerun_ms", "audit_ms"):
        result[key] = median(s[key] for s in steps)
    for a, b in [("off", "reference"), ("on", "off"), ("probe", "reference")]:
        if a in result:
            result[a+"_minus_"+b] = median(s["builds"][a]["ms"] - s["builds"][b]["ms"] for s in steps)
    if "probe" in result:
        probes = [s["builds"]["probe"]["probe"] for s in steps]
        result["probe_ms"] = {k: median(p["ms"][k] for p in probes) for k in probes[0]["ms"]}
        for k in ("mathpkg", "setmath", "symbols", "font_load"):
            result[k+"_pct"] = median(100*s["builds"]["probe"]["probe"]["ms"][k] /
                                      s["builds"]["probe"]["ms"] for s in steps)
        result["index_ms"] = median(sum(p["index_ms"]) for p in probes)
    return result


def run(args):
    twins, profile = args.twins.resolve(), args.profile.resolve()
    launchers, fmt = profile_engine.engines(twins, profile)
    baseline = json.loads((twins / "build.json").read_text())
    observer = json.loads((profile / "profile.json").read_text())
    require(baseline["optimization"] == "O2" and baseline["recipe"][0] == observer["recipe"][0],
            "Require the same O2 configuration for both engines")
    root = bp.native.destination(args.output)
    report = dict(checked=False, host=bench.measurements.host(), case=args.case, fmt=fmt,
                  reference=review.sha(twins / "bin/luahbtex"), profile=review.sha(profile / "bin/novatex"),
                  build=review.sha(twins / "build.json"), runs=[])
    try:
        for i in range(args.runs):
            order = MODES[i % 3:] + MODES[:i % 3]
            if args.case != "book":
                order += ("probe",)
            entry = dict(order=(*order, "clean"), steps=[])
            report["runs"].append(entry)
            with tempfile.TemporaryDirectory(dir=root) as temp:
                trial(args.case, order, launchers, fmt, entry, Path(temp))
        require(profile_engine.engines(twins, profile) == (launchers, fmt), "Changed native build")
        report["summary"] = [summarize([run["steps"][i] for run in report["runs"]]) for i in (0, 1)]
        report["checked"] = True
        print(report["summary"])
    finally:
        bench.save_report(report, root / "profile.json")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("twins", "profile", "output"):
        cli.add_argument("--"+name, type=Path, required=True)
    cli.add_argument("--case", choices=("echo", "holdout", "book"), required=True)
    cli.add_argument("--runs", type=int, choices=(1, 3, 6), default=3)
    run(cli.parse_args())
