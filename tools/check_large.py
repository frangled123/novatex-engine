#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Replay a complete lecture, illustrated atlas and book with independent content controls."""

import argparse
from pathlib import Path
import re
import subprocess

if __package__:
    from . import bench, bench_edits, bench_session, build_twins as native, check_twins
else:
    import bench
    import bench_edits
    import bench_session
    import build_twins as native
    import check_twins

require = check_twins.require
ROOT = native.ROOT / "benchmarks/large"
CASES = {
    "lecture": ("notes.tex", b"0.125", b"0.250"),
    "atlas": ("phases.tex", b"1.75", b"2.75"),
    "book": ("marsh.tex", br"\sheet{Rush bed}",
             b"\\noindent Extra survey sheet.\\clearpage\n\\sheet{Rush bed}"),
}


def sources(case, edited):
    files = {p.name: p.read_bytes() for p in sorted((ROOT / case).glob("*.tex"))}
    name, old, new = CASES[case]
    require(files[name].count(old) == 1, "Missing or ambiguous edit anchor")
    if edited:
        files[name] = files[name].replace(old, new)
    return files


def check_contents(folder, case, edited, pages):
    count = {"lecture": 17, "atlas": 7, "book": 50 + int(edited)}[case]
    require(len(pages) == count, f"Expected {count} pages")
    text = [" ".join(page["words"]) for page in pages]
    aux = (folder / "main.aux").read_text(encoding="utf-8")
    toc = (folder / "main.toc").read_text(encoding="utf-8")
    labels = re.findall(r"\\newlabel\{terminal\}\{\{[^}]*\}\{(\d+)\}", aux)
    require(labels == [str(count)] and f"Final page {count}." in text[0]
            and "Terminal marker." in text[-1], "Missing or stale terminal reference")
    targets = ([3, 15, 27, 39 + int(edited)] if case == "book" else list(range(2, count + 1)))
    lines = re.findall(r"\\contentsline\s*\{(?:chapter|section)\}\{.*?\}\{(\d+)\}", toc)
    require(list(map(int, lines)) == targets, "Wrong table of contents destinations")
    cards = 48 if case == "book" else count - 1
    writes = (folder / "main.cards").read_text(encoding="ascii").splitlines()
    require(writes == [f"card-{i}" for i in range(1, cards + 1)], "Missing, repeated or reordered writes")
    if case == "lecture":
        value = "0.250" if edited else "0.125"
        for i, page in enumerate(pages[1:], 1):
            require("XITSMath-Regular" in page["fonts"] and any(f.startswith("FandolSong") for f in page["fonts"])
                    and f"Step {value}." in text[i], f"Wrong lecture font or step on page {i+1}")
    if case == "book":
        require(sum("Extra survey sheet." in t for t in text) == int(edited), "Wrong insert count")
        require(all(f"ledger closes on page {count}." in t for t in text[2:] if "Sheet " in t),
                "Stale book running reference")
    return dict(terminal=count, toc=targets, writes=cards)


def build(engine, folder, case, edited, files, previous, report, evidence):
    bench_session.stage(folder, files)
    before = bench.auxiliary_state(folder)
    require(before == previous, "Stale working directory")
    row = {"aux_before": before}
    bench.compile_project(engine, folder, row, before or None)
    require(all((folder / name).read_bytes() == value for name, value in files.items()), "Source changed")
    row.update(bench.fingerprint(folder / "main.pdf", 120, include_words=True, evidence=evidence))
    row["controls"] = check_contents(folder, case, edited, row["pages"])
    # Compare painted glyphs in addition to the ordinary normalized PDF fields.
    row["glyphs"] = [bench.measurements.digest(page["glyphs"]) for page in evidence]
    for page in row["pages"]:
        del page["words"]
    row["cards_sha256"] = native.sha(folder / "main.cards")
    row["manifest_sha256"] = bench.measurements.register_inputs(folder, report["manifests"])
    manifest = report["manifests"][row["manifest_sha256"]]
    actual = [(f["name"], f["sha256"]) for f in manifest["files"] if f["scope"] == "project"]
    require(sorted(actual) == sorted(bench_edits.identify(files)["source_sha256"].items()),
            "Missing or changed project input")
    return row


def diagnostic(engine, folder, case):
    files = sources(case, True)
    name = CASES[case][0]
    lines = files[name].splitlines(keepends=True)
    line = len(lines) // 2 + 1
    lines.insert(line - 1, b"\\NovaInvalidCommand\n")
    files[name] = b"".join(lines)
    bench_session.stage(folder, files)
    args = [engine, "-file-line-error", "-halt-on-error", "-interaction=nonstopmode",
            "-no-shell-escape", "--nosocket", "main.tex"]
    proc = subprocess.run(args, cwd=folder, env=bench.ENV, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    log = (folder / "main.log").read_text(errors="replace")
    require(proc.returncode == 1 and f"{name}:{line}: Undefined control sequence" in log
            and "NovaInvalidCommand" in log, f"Wrong diagnostic for {name}:{line}")
    return dict(file=name, line=line, exit=proc.returncode, **bench_edits.identify(files))


def compare(case, edited, pair, evidence, previous, row):
    a, b = pair["reference"], pair["candidate"]
    diff = bench.compare(a, b, evidence["reference"], evidence["candidate"], row)
    diff.extend(key for key in ("controls", "glyphs", "cards_sha256", "manifest_sha256") if a[key] != b[key])
    if previous:
        if previous["pages"] == b["pages"]:
            diff.append("invisible edit")
        if case == "atlas":
            for old, new in zip(previous["pages"][1:], b["pages"][1:], strict=True):
                if old["pixels"] == new["pixels"] or old["text"] != new["text"]:
                    diff.append("expected drawing-only change")
    row["differences"] = diff
    require(not diff, f"Large project mismatch {case} {edited} {diff}")


def run_case(root, case, paths, report):
    previous = None
    for edited in (False, True):
        files = sources(case, edited)
        roles = list(reversed(paths)) if edited else list(paths)
        row = dict(case=case, edited=edited, **bench_edits.identify(files), order=roles, builds={})
        report["pairs"].append(row)
        evidence = {role: [] for role in paths}
        for role in roles:
            directory = root / (case + ("-working" if role == "candidate" else f"-clean-{int(edited)}"))
            before = previous["aux"] if role == "candidate" and previous else {}
            row["builds"][role] = build(paths[role], directory, case, edited, files, before, report,
                                        evidence[role])
        compare(case, edited, row["builds"], evidence, previous, row)
        previous = row["builds"]["candidate"]
        print("Large PDF", case, "edited" if edited else "seed", previous["controls"],
              "passes", [row["builds"][role]["passes"] for role in paths], flush=True)
    errors = {role: diagnostic(engine, root / (case + "-error-" + role), case)
              for role, engine in paths.items()}
    require(errors["reference"] == errors["candidate"], "Different diagnostics")
    report["diagnostics"][case] = errors
    print("Large diagnostic", case, errors["candidate"]["file"], errors["candidate"]["line"], flush=True)


def run(args):
    if args.twins:
        paths, record = check_twins.verify_install(args.twins.resolve())
    else:
        paths = {k: bench.executable("lualatex") for k in native.PROGRAMS}
        record = None
    out = native.destination(args.output)
    report = bench.report_header(paths, 120, "large-projects")
    report.update(build=record, pairs=[], diagnostics={}, manifests={}, checked=False)
    for path in (__file__, bench_session.__file__, bench_edits.__file__):
        report["runner_sha256"][Path(path).name] = native.sha(Path(path))
    try:
        for case in CASES if args.case == "all" else [args.case]:
            run_case(out, case, paths, report)
        if args.twins:
            require(check_twins.verify_install(args.twins.resolve())[1] == record, "Changed native build")
        report["checked"] = True
    finally:
        bench.save_report(report, out / "large.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", choices=["all", *CASES], default="all")
    run(parser.parse_args())
