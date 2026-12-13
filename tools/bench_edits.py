#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Replay a fixed edit history against a clean build per revision, defaulting to LuaLaTeX."""

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

if __package__:
    from . import bench
else:
    import bench


FIXTURE = bench.ROOT / "benchmarks" / "edits"
FILES = ("main.tex", "tide.tex")
EDITS = (
    ("first", "main.tex", b"four herons", b"five herons"),
    ("middle", "main.tex", b"At noon we checked",
     b"\\newpage\n\\section{Midday crossing}\nAt noon we mapped"),
    ("last", "main.tex", b"seven herons", b"nine herons"),
    ("preamble", "main.tex", b"Otter Bend", b"Upper Otter Bend"),
    ("external", "tide.tex", b"eighty centimetres", b"sixty centimetres"),
)


def history():
    """Freeze cumulative, two-file snapshots without touching the originals."""
    sources = {name: (FIXTURE / name).read_bytes() for name in FILES}
    yield "seed", sources, list(FILES)
    yield "unchanged", sources, []
    for step, name, old, new in EDITS:
        if sources[name].count(old) != 1 or old == new:
            raise RuntimeError(f"Invalid edit anchor for {step} in {name}")
        sources = {**sources, name: sources[name].replace(old, new)}
        yield step, sources, [name]


def identify(sources):
    hashes = {name: bench.sha(data) for name, data in sources.items()}
    manifest = json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()
    return {"revision": bench.sha(manifest), "source_sha256": hashes}


tex_inputs = bench.measurements.tex_inputs


def select_history(only):
    """A focused measurement starts from the actual preceding revision."""
    frames = list(history())
    if not only:
        return frames
    for index, item in enumerate(frames[1:], 1):
        if item[0] == only:
            return [("seed", frames[index - 1][1], list(FILES)), item]
    raise ValueError("Unknown edit")


def references(text, aux):
    """Read (section, page) three ways, specific to this fixture and its one label."""
    printed = re.search(r"\bSection (\d+) on page (\d+)\.", text[0])
    label = re.search(r"(?m)^\\newlabel\{sec:dusk\}\{\{(\d+)\}\{(\d+)\}", aux)
    heading = re.match(r"(\d+) Evening survey\b", text[-1])
    return {
        "printed": list(map(int, printed.groups())) if printed else None,
        "label": list(map(int, label.groups())) if label else None,
        "target": [int(heading[1]), len(text)] if heading else None,
    }


def build(engine, folder, dpi, evidence=None):
    result = {"aux_before": bench.auxiliary_state(folder)}
    try:
        staged = {name: (folder / name).read_bytes() for name in FILES}
        result["revision"] = identify(staged)["revision"]
        bench.compile_project(engine, folder, result, result["aux_before"] or None)
        result.update(bench.fingerprint(folder / "main.pdf", dpi, include_words=True, evidence=evidence))
        text = [" ".join(page.pop("words")) for page in result["pages"]]
        aux = (folder / "main.aux").read_text(encoding="utf-8")
        result["references"] = references(text, aux)
    except (OSError, RuntimeError, subprocess.SubprocessError, ET.ParseError) as exc:
        # Keep paths, process arguments and TeX log excerpts out of portable reports.
        print(f"Build failed: {exc}", file=sys.stderr)
        result["error"] = (str(exc).partition("\n")[0] if isinstance(exc, RuntimeError)
                           else type(exc).__name__)
    if times := result.get("passes_ms"):
        result["first_pass_ms"] = times[0]
        result["rerun_ms"] = round(sum(times[1:]), 3)
    return result


def check_build(row, revision, expected):
    if "error" in row:
        return [row["error"]]
    failures = []
    if row["revision"] != revision:
        failures.append("wrong source revision")
    if not row["aux_before"] and row["passes"] < 2:
        failures.append("fresh forward reference did not run twice")
    for key, value in row["references"].items():
        if value != expected:
            failures.append(f"sec:dusk {key} {value} expected {expected}")
    return failures


def check_pair(entry, prior, evidence, prior_evidence):
    retained = entry["builds"]["retained"]
    clean = entry["builds"]["clean"]
    failures = []
    if retained["aux_before"] != prior["aux"]:
        failures.append("retained auxiliary input changed")
    if clean["aux_before"]:
        failures.append("clean tree has auxiliary input")
    if "error" not in clean and "error" not in retained:
        failures.extend(bench.compare(clean, retained, evidence["clean"], evidence["retained"], entry))
        if not entry["changed_files"]:
            seed_diff = bench.compare(prior, clean, prior_evidence, evidence["clean"], entry)
            failures.extend(f"seed {d}" for d in seed_diff)
        elif clean["pages"] == prior["pages"]:
            failures.append("edit had no visible effect")
    return failures


def stage(root, step, sources, changed):
    retained = root / "retained"
    retained.mkdir(exist_ok=True)
    for name in changed:
        (retained / name).write_bytes(sources[name])
    folders = {"retained": retained}
    if step != "seed":
        # Never copy auxiliary state or other generated files to the control.
        clean = root / step
        clean.mkdir()
        for name, data in sources.items():
            (clean / name).write_bytes(data)
        folders["clean"] = clean
    return folders


def save_failure(out, folders):
    dest = Path(tempfile.mkdtemp(prefix="failed-edit-", dir=out))
    for name, folder in folders.items():
        shutil.copytree(folder, dest / name, ignore=shutil.ignore_patterns("*.fls", "*.log"))
    return dest.name


def replay(engine, dpi, number, out, only=None, manifests=None, candidate=None):
    trace = {"run": number, "seed": None, "steps": []}
    prior = None
    prior_evidence = None
    if manifests is None:
        manifests = trace["manifests"] = {}
    with tempfile.TemporaryDirectory(prefix="edit-", dir=out) as tmp:
        root = Path(tmp)
        for i, (step, sources, changed) in enumerate(select_history(only)):
            folders = stage(root, step, sources, changed)
            before = root / (step + "-input")
            shutil.copytree(folders["retained"], before,
                            ignore=shutil.ignore_patterns("*.pdf", "*.fls", "*.log"))
            order = list(folders)
            if (number + i) % 2:
                order.reverse()
            expected = [3, 3] if b"Midday crossing" in sources["main.tex"] else [2, 2]
            entry = dict(identify(sources), step=step, changed_files=changed, expected_ref=expected,
                         order=order, builds={}, failures=[])
            builds = entry["builds"]
            failures = entry["failures"]
            evidence = {name: [] for name in order}
            for name in order:
                binary = candidate if name == "retained" and candidate else engine
                row = builds[name] = build(binary, folders[name], dpi, evidence[name])
                if "error" not in row:
                    row["manifest_sha256"] = bench.measurements.register_inputs(folders[name], manifests)
                for issue in check_build(row, entry["revision"], expected):
                    failures.append(f"{name} {issue}")
            if prior is None:
                trace["seed"] = entry
            else:
                entry["previous_revision"] = prior["revision"]
                failures.extend(check_pair(entry, prior, evidence, prior_evidence))
                trace["steps"].append(entry)
            if failures:
                entry["failure_dir"] = save_failure(out, {"input": before, **folders})
            prior = builds["retained"]
            prior_evidence = evidence["retained"]
            if "error" in prior or (step == "seed" and failures):
                break  # There is no valid auxiliary state to carry into the next step.
    return trace


def edit_summary(traces):
    groups = {}
    for trace in traces:
        for item in trace["steps"]:
            groups.setdefault(item["step"], []).append(item["builds"])
    return {
        step: {"clean": bench.summary([pair["clean"] for pair in pairs]),
               "retained": bench.summary([pair["retained"] for pair in pairs]),
               **bench.measurements.paired_summary((pair["clean"], pair["retained"]) for pair in pairs)}
        for step, pairs in groups.items()
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", default="lualatex", help="Engine for each clean build")
    parser.add_argument("--candidate", help="Engine for seed and retained builds (defaults to reference)")
    parser.add_argument("--only", choices=["unchanged", *(item[0] for item in EDITS)],
                        help="Measure one step, rebuilding its predecessor in each trace")
    args = bench.parse_options(parser)
    engine = bench.executable(args.reference)
    engines = {"reference": engine}
    if args.candidate:
        engines["candidate"] = bench.executable(args.candidate)
    report = bench.report_header(engines, args.dpi, "edit-replay")
    report.setdefault("runner_sha256", {})[Path(__file__).name] = bench.sha(Path(__file__).read_bytes())
    report["manifests"] = {}
    report["only"] = args.only
    out = bench.ROOT / "out"
    out.mkdir(exist_ok=True)
    status = 0
    for phase, count in (("warmups", args.warmups), ("runs", args.runs)):
        report[phase] = []
        for number in range(1, count + 1):
            print(phase, number, flush=True)
            trace = replay(engine, args.dpi, number, out, args.only, report["manifests"],
                           candidate=engines.get("candidate"))
            report[phase].append(trace)
            for item in [trace["seed"], *trace["steps"]]:
                rows = item["builds"]
                if item["failures"]:
                    status = max(status, 2 if any("error" in r for r in rows.values()) else 1)
                timings = [f"{name} {row.get('ms', '?')} ms/{row.get('passes', 0)} passes"
                           for name, row in rows.items()]
                print(item["step"], item["revision"][:12], *timings, item["failures"] or "OK",
                      item.get("failure_dir", ""), flush=True)
                if "first_difference" in item:
                    print(json.dumps(item["first_difference"], ensure_ascii=False), file=sys.stderr)
    if not status:
        report["clean_minus_retained"] = edit_summary(report["runs"])
    bench.save_report(report, args.output)
    return status


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError, ET.ParseError) as exc:
        print(f"NovaTeX edit check failed: {exc}", file=sys.stderr)
        sys.exit(2)
