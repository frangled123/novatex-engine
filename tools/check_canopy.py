#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compare the opt-in callback layout on a complete report, then a held-out lecture."""

import argparse
import json
from pathlib import Path
import re
import subprocess

if __package__:
    from . import canopy, check_large, check_reservoir as base
else:
    import canopy
    import check_large
    import check_reservoir as base

c, exp = base.c, base.exp
require = c.require
FAIL = br"""\documentclass{article}
\begin{document}
\directlua{
  local t=lua.get_functions_table()
  nvFail=luatexbase.new_luafunction("canopy-error") tex.count[255]=nvFail
  t[nvFail]=function(i) assert(i==nvFail) error("canopy-callback") end
}
\luafunction\count255\relax
\end{document}
"""


def validate(folder, row, value):
    pages = row["pages"]
    require(len(pages) == 9 and row.get("events") == "open\nclose\n", "Wrong pages or Lua mutations")
    targets = [{a["target"].get("page") for a in page["links"]} for page in pages]
    require([b["target"].get("page") for b in row["bookmarks"]] == [2, 4, 6, 8]
            and {2, 4, 6, 8, 9} <= targets[0] and 8 in targets[1] and 2 in targets[3]
            and {2, 4, 6} <= targets[-1], "Stale canopy targets")
    text = [" ".join(p.split()) for p in c.bench.run(["pdftotext", "main.pdf", "-"], folder).decode().split("\f")]
    require("Field protocol on page 2. Summary on page 9." in text[0]
            and f"First band on page 2. Revision {value}." in text[8]
            and "外排累计平均" in text[2].replace(" ", ""), "Wrong canopy reading")
    require(all(any(f.startswith("FandolSong") for f in p["fonts"]) for p in pages)
            and all("XITSMath-Regular" in pages[i]["fonts"] for i in (3, 4, 5)), "Missing fonts")
    aux = (folder / "main.aux").read_text()
    toc = (folder / "main.toc").read_text()
    require(re.findall(r"\}\{(\d+)\}\{section\.\d+\}", toc) == ["2", "4", "6", "8"]
            and r"\newlabel{endnote}{{4}{9}" in aux and r"\newlabel{eq:balance}{{1}{4}" in aux,
            "Stale table of contents or labels")
    log = (folder / "main.log").read_text(errors="replace")
    row["warnings"] = [s for s in log.splitlines() if "Warning:" in s or "Underfull " in s]
    require("Package canopy Warning: Synthetic observations only on input line 41." in row["warnings"],
            "Missing observation warning")
    names = [p for p in row["local_order"] if p.endswith(".tex")]
    require(names == ["main.tex", "constants.tex", "field.tex", "balance.tex", "inference.tex", "rounds.tex"]
            and "strip.png" in row["local_order"], "Incomplete input trace")


def callback_fault(root, paths):
    """A changed Lua error stack must fail even if all successful PDFs agree."""
    errors = {}
    for mode, path in [*paths.items(), ("invalid", paths["default"])]:
        folder = root / ("lua-" + mode)
        c.replay.stage(folder, {"main.tex": FAIL})
        env = dict(c.bench.ENV)
        if mode == "invalid":
            env["NOVATEX_SLOTS"] = "unknown"
        p = subprocess.run([path, "-interaction=nonstopmode", "-halt-on-error", "-file-line-error",
                            "-no-shell-escape", "--nosocket", "main.tex"], stdin=subprocess.DEVNULL,
                           capture_output=True, cwd=folder, env=env, timeout=120)
        log = (folder / "main.log").read_text(errors="replace")
        context = re.search(r"canopy-callback.*?l\.8 [^\n]*", log, re.S)
        require(p.returncode == 1 and not (folder / "main.pdf").exists() and context
                and "stack traceback:" in context[0] and r"\luafunction" in context[0]
                and "main.tex:8:" in log, "Incorrect Lua failure location")
        stderr = p.stderr.decode(errors="replace")
        markers = re.findall(r"NOVATEX_SLOTS_V1 (\d+) (\d+)", stderr)
        require((len(markers) == 1 and int(markers[0][0]) > 0 and markers[0][1] == "1") if mode == "on"
                else not markers, "Incorrect callback error count")
        require(("NovaTeX slots off: unknown setting" in stderr) == (mode == "invalid"), "Switch fallback")
        errors[mode] = dict(context=context[0], markers=markers, code=p.returncode)
    require(len({x["context"] for x in errors.values()}) == 1, "Changed Lua traceback")
    return errors


def run_trial(root, paths, fmt, report, last, files, order, item, value):
    trial = item["builds"]
    item.update(order=order, status="failed")
    for mode in order:
        row = trial[mode] = {}
        folder = root / mode
        start = c.CLOCK()
        if last:
            require(c.bench.auxiliary_state(folder) == last[mode]["aux"], "Untracked auxiliary change")
        (folder / "main.events").unlink(missing_ok=True)
        c.replay.full({"reference": paths[mode]}, folder, row, files, cold=not last)
        row["workflow_ms"] = c.session.elapsed(start)
        exp.check_sample("slots", row, mode == "on")
        c.sample(folder, files, row, report, [])
        validate(folder, row, value)
        row["checked_ms"] = c.session.elapsed(start)
    base.compare(trial, report, fmt)
    if last:
        previous, current = last["reference"]["pages"], trial["reference"]["pages"]
        changed = item["changed_pages"] = [i+1 for i, (a, b) in enumerate(zip(previous, current)) if a != b]
        require(changed, "Invisible edit")
        if item["step"] in ("external", "tail"):
            require(changed == ([3] if item["step"] == "external" else [9]), "Edit escaped expected page")
    item["status"] = "verified"
    print("Checked canopy", item["step"], value, order, trial["reference"]["passes"],
          trial["on"]["processes"][-1]["experiments"], flush=True)
    return trial


def holdout(root, paths, fmt, report):
    """Use an existing untouched lecture with independent contents, writes and labels."""
    previous = before_files = {}
    for edited in (False, True):
        files = check_large.sources("lecture", edited)
        item = c.provenance(before_files, files, "first" if not edited else "external")
        order = exp.ORDERS[5 if edited else 0]
        item["order"] = order
        report["holdout"].append(item)
        trial = item["builds"]
        for mode in order:
            folder = root / ("lecture-" + mode)
            before = previous[mode]["aux"] if previous else {}
            row = trial[mode] = check_large.build(paths[mode], folder, "lecture", edited, files, before, report, [])
            exp.check_sample("slots", row, mode == "on")
            row.update(events=row["cards_sha256"], local_order=c.local_order(folder),
                       warnings=[s for s in (folder / "main.log").read_text(errors="replace").splitlines()
                                 if "Warning:" in s or "Underfull " in s])
        base.compare(trial, report, fmt)
        previous, before_files = trial, files
        print("Verified held-out lecture", item["step"], len(previous["on"]["pages"]), flush=True)


def run(args):
    twins, variant = args.twins.resolve(), args.variant.resolve()
    c.bench.ENV.pop("NOVATEX_SLOTS", None)
    paths, fmt = exp.engines(twins, variant, "slots")
    root = c.native.destination(args.output)
    report = c.bench.report_header(paths, 120, "canopy")
    report.update(checked=False, smoke=args.smoke, manifests={}, edits=[], samples=[], holdout=[],
                  build=json.loads((twins / "build.json").read_text()),
                  experiment=json.loads((variant / "slots.json").read_text()))
    for file in (__file__, canopy.__file__, base.__file__, check_large.__file__, exp.__file__, c.__file__):
        report["runner_sha256"][Path(file).name] = c.native.sha(Path(file))
    try:
        report["callback_faults"] = callback_fault(root, paths)
        print("Verified invalid switch and Lua traceback at line 8", flush=True)
        originals = last = {}
        for i, (label, files) in enumerate(canopy.revisions()):
            if args.smoke and i:
                break
            order = list(exp.ORDERS[i % 6])
            if not i:
                order.append("default")
            item = c.provenance(originals, files, label)
            report["edits"].append(item)
            last = run_trial(root, paths, fmt, report, last, files, order, item, 19)
            originals = files
        report["diagnostics"] = base.bad_input(root, paths, originals)
        report["sequence_ms"] = {k: round(sum(e["builds"][k]["workflow_ms"] for e in report["edits"]), 3)
                                 for k in exp.MODES}
        before = originals
        for i in range(args.runs):
            value = 20 + i
            data = originals["constants.tex"].replace(b"{19}", ("{" + str(value) + "}").encode())
            current = {**originals, "constants.tex": data}
            item = c.provenance(before, current, "tail")
            report["samples"].append(item)
            last = run_trial(root, paths, fmt, report, last, current, exp.ORDERS[i % 6], item, value)
            before = current
        for key in ("workflow_ms", "checked_ms"):
            report[key] = exp.summarize([
                {mode: dict(ms=row[key]) for mode, row in s["builds"].items()} for s in report["samples"]])
        if not args.smoke:
            holdout(root, paths, fmt, report)
        require(exp.engines(twins, variant, "slots") == (paths, fmt), "Experiment changed during run")
        report["checked"] = True
        print("Verified canopy diagnostic", report["diagnostics"]["on"], report["workflow_ms"], flush=True)
    finally:
        c.bench.save_report(report, root / "canopy.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, default=Path("out/twins"))
    parser.add_argument("--variant", type=Path, default=Path("out/slots"))
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--smoke", action="store_true", help="Only first, faults and one tail edit")
    parser.add_argument("--output", type=Path, required=True)
    opts = parser.parse_args()
    if not 1 <= opts.runs <= 60 or (opts.smoke and opts.runs != 1):
        parser.error("Choose 1..60 edits, or one in smoke mode")
    run(opts)
