#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Complete reservoir report and an independent macro-scanner experiment."""

import argparse
import json
from pathlib import Path
import re
import subprocess

if __package__:
    from . import chapter_replay as c, bench_experiment as exp, check_nodes, check_tokens, profile_engine
else:
    import chapter_replay as c
    import bench_experiment as exp
    import check_nodes
    import check_tokens
    import profile_engine

FIXTURE = c.native.ROOT / "benchmarks/reservoir"


def revisions():
    files = {p.name: p.read_bytes() for p in FIXTURE.glob("*.tex")}
    yield "first", files
    for label, name, old, new in [
        ("preamble", "main.tex", "linkcolor=blue", "linkcolor=teal"),
        ("early", "basin.tex", "刻度板", "防水刻度板"),
        ("middle", "ledger.tex", "独立读数", "由两人共同读数"),
        ("late", "bounds.tex", "增加次数", "重复测量"),
        ("external", "constants.tex", "{2.2}", "{1.9}"),
    ]:
        c.require(files[name].count(old.encode()) == 1, f"Ambiguous {label}")
        files = {**files, name: files[name].replace(old.encode(), new.encode())}
        yield label, files


def validate(folder, row, value):
    pages = row["pages"]
    receipt = "basin:2\nledger:3\nbounds:4\n"
    c.require(len(pages) == 4 and row.get("events") == receipt, "Wrong pages or writes")
    targets = [{a["target"].get("page") for a in page["links"]} for page in pages]
    c.require([b["target"].get("page") for b in row["bookmarks"]] == [2, 3, 4]
              and {2, 3, 4} <= targets[0] and 3 in targets[1] and 2 in targets[2] and 2 in targets[3],
              "Wrong reservoir navigation")
    text = [" ".join(p.split()) for p in c.bench.run(["pdftotext", "main.pdf", "-"], folder).decode().split("\f")]
    c.require("Last page 4." in text[0] and f"First section on page 2. Samples {value}." in text[3]
              and "累计溢流" in text[2].replace(" ", ""), "Wrong paper references or ledger")
    c.require(all(any(f.startswith("FandolSong") for f in p["fonts"]) for p in pages)
              and "XITSMath-Regular" in pages[1]["fonts"], "Missing fonts")
    aux = (folder / "main.aux").read_text()
    toc = (folder / "main.toc").read_text()
    c.require(re.findall(r"\}\{(\d+)\}\{section\.\d+\}", toc) == ["2", "3", "4"]
              and r"\newlabel{bounds}{{3}{4}" in aux and r"\newlabel{eq:store}" in aux, "Stale labels")
    log = (folder / "main.log").read_text(errors="replace")
    c.require(log.count("RESERVOIR-CHECK=[A][B][C](DE)") == 1, "Wrong argument expansion")
    row["warnings"] = [s for s in log.splitlines() if "Warning:" in s or "Underfull " in s]


def build(folder, files, previous, path, row, report, mode, value):
    start = c.CLOCK()
    if previous:
        c.require(c.bench.auxiliary_state(folder) == previous["aux"], "Stale retained state")
    (folder / "main.events").unlink(missing_ok=True)
    c.replay.full({"reference": path}, folder, row, files, cold=not previous)
    row["workflow_ms"] = c.session.elapsed(start)
    exp.check_sample("argument", row, mode == "on")
    c.sample(folder, files, row, report, [])
    validate(folder, row, value)
    row["checked_ms"] = c.session.elapsed(start)


def compare(trial, report, fmt):
    ref = trial["reference"]
    for name, other in trial.items():
        if name == "reference":
            continue
        c.check_twins.check_pair(ref, other, report["manifests"], fmt, name)
        changes = c.bench.differences(ref, other)
        changes.extend(k for k in ("warnings", "glyphs", "events", "local_order", "passes")
                       if other[k] != ref[k])
        other["differences"] = changes
        c.require(not changes, f"Reservoir mismatch {name} {changes}")


def bad_input(root, paths, files):
    faults = {}
    changed = {**files, "constants.tex": files["constants.tex"] + b"\\WrongLevel\n"}
    count = len(changed["constants.tex"].splitlines())
    for mode, launcher in paths.items():
        folder = root / ("error-" + mode)
        c.replay.stage(folder, changed)
        result = subprocess.run([launcher, "-interaction=nonstopmode", "-halt-on-error", "-no-shell-escape",
                                 "--nosocket", "-file-line-error", "main.tex"], cwd=folder, env=c.bench.ENV,
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        log = (folder / "main.log").read_text(errors="replace")
        location = f"constants.tex:{count}: Undefined control sequence."
        c.require(result.returncode == 1 and location in log and f"l.{count} \\WrongLevel" in log
                  and not (folder / "main.pdf").exists(), "Missing external file diagnostic")
        faults[mode] = dict(exit=result.returncode, diagnostic=location)
    return faults


def run(args):
    twins, variant = args.twins.resolve(), args.variant.resolve()
    c.bench.ENV.pop("NOVATEX_ARGUMENT", None)
    c.bench.ENV.pop("NOVATEX_PROFILE", None)
    name = "profile" if args.profile else "argument"

    def installed():
        if args.profile:
            return profile_engine.engines(twins, variant)
        return exp.engines(twins, variant, "argument")

    paths, fmt = installed()
    root = c.native.destination(args.output)
    report = c.bench.report_header(paths, 120, "reservoir")
    report.update(checked=False, manifests={}, edits=[], samples=[],
                  build=json.loads((twins / "build.json").read_text()),
                  experiment=json.loads((variant / (name + ".json")).read_text()))
    report["runner_sha256"][Path(__file__).name] = c.native.sha(Path(__file__))
    try:
        if args.profile:
            trial = report["profile"] = {}
            _, files = next(revisions())
            for mode in exp.MODES:
                row = trial[mode] = {}
                folder = c.full(dict(reference=paths[mode]), root / mode, files, row)
                c.sample(folder, files, row, report, [])
                validate(folder, row, 18)
                profile_engine.check_sample(row, mode == "on", "reservoir")
            compare(trial, report, fmt)
            report["summary"] = profile_engine.summarize([trial])
            print("Reservoir phase probe", report["summary"]["median_self_ms"], flush=True)
            c.require(installed() == (paths, fmt), "Profile changed during run")
            report["checked"] = True
            return
        for label, checker in (("macros", check_tokens.check), ("nodes", check_nodes.check)):
            (root / label).mkdir()
            report[label] = dict(traces={}, manifests={})
            checker(root / label, report[label], paths, fmt, "argument")
            print("Verified argument control", label, flush=True)
        try:
            c.bench.ENV["NOVATEX_ARGUMENT"] = "unknown"
            report["invalid"] = check_tokens.check_error(root, paths["default"], "invalid", "argument")
        finally:
            c.bench.ENV.pop("NOVATEX_ARGUMENT", None)
        c.require(report["invalid"]["context"] == report["macros"]["traces"]["reference"]["error"]["context"],
                  "Invalid setting changed context")
        last = {}
        originals = {}
        for i, (label, files) in enumerate(revisions()):
            order = list(exp.ORDERS[i % 6])
            if not i:
                order.append("default")
            item = c.provenance(originals, files, label)
            report["edits"].append(item)
            item["order"] = order
            trial = item["builds"]
            for mode in order:
                row = trial[mode] = {}
                build(root / mode, files, last.get(mode), paths[mode], row, report, mode, 18)
            compare(trial, report, fmt)
            if last:
                c.require(last["reference"]["pages"] != trial["reference"]["pages"], "Invisible edit")
            print("Checked reservoir", label, order, trial["reference"]["passes"],
                  trial["on"]["processes"][-1]["experiments"], flush=True)
            originals, last = files, trial
        report["faults"] = bad_input(root, paths, files)
        report["sequence_ms"] = {k: round(sum(e["builds"][k]["workflow_ms"] for e in report["edits"]), 3)
                                 for k in exp.MODES}
        for i in range(args.runs):
            value = 20 + i
            data = files["constants.tex"].replace(b"{18}", ("{" + str(value) + "}").encode())
            current = {**files, "constants.tex": data}
            order = exp.ORDERS[i % 6]
            trial = {}
            report["samples"].append(dict(order=order, builds=trial, **c.edits.identify(current)))
            for mode in order:
                row = trial[mode] = {}
                build(root / mode, current, last[mode], paths[mode], row, report, mode, value)
            compare(trial, report, fmt)
            c.require(last["reference"]["pages"][:3] == trial["reference"]["pages"][:3] and
                      last["reference"]["pages"][3] != trial["reference"]["pages"][3], "Stale samples")
            print("Checked reservoir tail", i + 1, order, flush=True)
            last = trial
        report["summary"] = exp.summarize([
            {mode: dict(ms=row["workflow_ms"]) for mode, row in s["builds"].items()} for s in report["samples"]])
        c.require(installed() == (paths, fmt), "Changed argument build")
        report["checked"] = True
        print("Verified reservoir diagnostic", report["faults"]["on"], report["summary"], flush=True)
    finally:
        c.bench.save_report(report, root / "reservoir.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, default=Path("out/twins"))
    parser.add_argument("--variant", type=Path, default=Path("out/argument"))
    parser.add_argument("--profile", action="store_true", help="Only probe the separate timing build")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--output", type=Path, required=True)
    opts = parser.parse_args()
    if opts.profile and opts.runs != 1:
        parser.error("Keep the single phase probe separate from performance pairs")
    if not 1 <= opts.runs <= 60:
        parser.error("Choose 1..60 edits")
    run(opts)
