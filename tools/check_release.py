#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Audit a Linux source build and compare independently dumped LuaLaTeX formats."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

if __package__:
    from . import bench, bench_edits as edits, build_twins as native, check_twins, release_inputs
else:
    import bench
    import bench_edits as edits
    import build_twins as native
    import check_twins
    import release_inputs

require = release_inputs.require
review_sources = release_inputs.review_sources


def check_environment(report, current, suite):
    fields = ("system", "arch", "dpi", "source_date_epoch", "engines", "pdf_readers")
    for field in fields:
        require(report[field] == current[field], f"Changed {field} for {suite}")
    scripts = dict(current["runner_sha256"])
    if suite == "edits":
        scripts["bench_edits.py"] = native.sha(Path(edits.__file__))
    require(report["runner_sha256"] == scripts, f"Stale benchmark {suite}")
    tools = dict(current["tools"])
    if suite != "extended":
        del tools["bibtex"], tools["kpsewhich"]
    require(report["tools"] == tools, f"Changed tools for {suite}")


def verify_baseline(build, checks, plan=None):
    launchers, record = check_twins.verify_install(build)
    require(record["builder_sha256"] == native.sha(Path(native.__file__)), "Stale native recipe")
    jobs = {arg[2:] for step in record["recipe"] for arg in step if arg.startswith("-j")}
    require(len(jobs) == 1 and record["recipe"] == native.recipe(int(next(iter(jobs)))) and
            record["format_args"] == list(native.FORMAT_ARGS), "Nonstandard native commands")
    require(record["binaries"]["reference"]["sha256"] == record["binaries"]["candidate"]["sha256"],
            "Independent native binaries differ")
    for name in native.PROGRAMS:
        require(not (build / name / "texk/web2c/luahbtex").is_symlink(), "Linked build output")
    require(not (build / "reference/texk/web2c/luahbtex").samefile(build / "candidate/texk/web2c/luahbtex"),
            "Shared build output")
    proof = json.loads((checks / "verified.json").read_text())
    require(proof["build_sha256"] == native.sha(build / "build.json"), "Wrong verified build")
    require(proof["lookup"]["reference"] == proof["lookup"]["candidate"] and
            proof["lookup"]["reference"]["format"]["sha256"] == record["format_sha256"],
            "Unverified lookup or format")
    reports = proof["reports_sha256"]
    require(set(reports) == {*bench.SUITES, "edits"}, "Incomplete native validation")
    current = bench.report_header(launchers, 120, "release-audit", ("bibtex", "kpsewhich"))
    if plan is None:
        plan = list(projects())
    for suite, digest in reports.items():
        path = checks / (suite + ".json")
        require(native.sha(path) == digest, f"Changed report {suite}")
        report = json.loads(path.read_text())
        check_environment(report, current, suite)
        review_sources.check_report(report, suite, plan)
    return launchers, record, proof


def redump(build, out, record):
    settings, configs = native.runtime(build, create=False)
    require(configs == record["texmf_cnf_sha256"], "Changed TeX configuration")
    directory = out / "formats"
    directory.mkdir()
    (out / "bin").mkdir()
    settings["TEXFORMATS"] = str(directory)
    native.run_logged([str(build / "bin/luahbtex"), *native.FORMAT_ARGS], directory,
                      {**bench.ENV, **settings}, directory / "init.log")
    launcher = native.wrapper(out, "candidate", settings, binary_root=build)
    return str(launcher), directory / "lualatex.fmt"


def pdf_body(path):
    # Reproduce print_ID in the pinned pdfgen.c. MD5 is used only to predict
    # the two path-dependent values. Both whole PDFs keep their original SHA-256.
    stamp = datetime.fromtimestamp(int(bench.ENV["SOURCE_DATE_EPOCH"]), timezone.utc)
    seed = stamp.strftime("%Y%m%dT%H%M%SZ").encode("ascii") + os.fsencode(path.resolve())
    identifier = hashlib.md5(seed, usedforsecurity=False).hexdigest().upper().encode("ascii")
    entry = b"/ID [ <" + identifier + b"> <" + identifier + b"> ]"
    data = path.read_bytes()
    require(data.count(entry) == 1 and data.count(identifier) == 2 and entry in data[-8192:],
            "Unexpected PDF trailer ID")
    return bench.sha(data.replace(entry, b"/ID [ <> <> ]"))


def inputs(folder, fmt, sha):
    lines = (folder / "main.fls").read_text(errors="replace").splitlines()
    formats = {(folder / line[6:]).resolve() for line in lines
               if line.startswith("INPUT ") and line.endswith(".fmt")}
    require(formats == {fmt}, "Wrong format loaded")
    manifest = bench.measurements.tex_inputs(folder)
    formats = [f for f in manifest["files"] if f["kind"] == "format"]
    require(len(formats) == 1 and formats[0]["sha256"] == sha, "Format changed during run")
    # Only this file is deliberately different. Compare all other input
    # identities, content hashes and read order without leaking absolute paths.
    formats[0]["sha256"] = "separate-format"
    return bench.measurements.digest(manifest)


def projects(revision="HEAD"):
    return review_sources.projects(review_sources.snapshot(native.ROOT, revision))


def compile_case(engine, folder, name, files, edit):
    if edit:
        row = edits.build(engine, folder, 120)
        target = [3, 3] if b"Midday crossing" in files["main.tex"] else [2, 2]
        require(not edits.check_build(row, edits.identify(files)["revision"], target),
                f"Bad edit or reference {name}")
    else:
        row = {}
        bench.compile_project(engine, folder, row)
        row.update(bench.fingerprint(folder / "main.pdf", 120))
        if name == "effects":
            events = (folder / "main.events").read_bytes()
            require(events == b"survey\n" * row["passes"], "Wrong Lua writes")
            row["aux"][".events"] = bench.sha(events)
    require(all((folder / key).read_bytes() == data for key, data in files.items()), "Sources changed")
    row["body_sha256"] = pdf_body(folder / "main.pdf")
    return row


def compare(out, launchers, formats, plan):
    hashes = {role: native.sha(fmt) for role, fmt in formats.items()}
    rows = []
    previous = None
    for name, files, changed in plan:
        edit = changed is not None
        pair = {}
        for role, engine in launchers.items():
            retained = edit and role == "candidate"
            directory = out / ("retained" if retained else f"{name}-{role}")
            directory.mkdir(exist_ok=retained)
            for key in changed if retained else files:
                (directory / key).write_bytes(files[key])
            item = compile_case(engine, directory, name, files, edit)
            if edit:
                expected = previous["aux"] if retained and previous else {}
                require(item["aux_before"] == expected, "Wrong auxiliary state")
            item["inputs"] = inputs(directory, formats[role], hashes[role])
            pair[role] = item
        a, b = pair["reference"], pair["candidate"]
        differences = bench.differences(a, b)
        if previous:
            if not changed:
                differences.extend("seed " + diff for diff in bench.differences(previous, a))
            elif previous["pages"] == a["pages"]:
                differences.append("edit had no visible effect")
        previous = b if edit else None
        for field in ("inputs", "body_sha256", "references"):
            if a.get(field) != b.get(field):
                differences.append(field)
        entry = dict(case=name, **edits.identify(files), builds=pair, differences=differences)
        bench.save_report(entry, out / (name + ".json"))
        require(not differences, f"Unexplained difference in {name} {differences}")
        rows.append(dict(case=name, pages=len(a["pages"]), passes=[a["passes"], b["passes"]],
                         report_sha256=native.sha(out / (name + ".json"))))
        print("Release PDF", name, len(a["pages"]), "pages, verified trailer IDs", flush=True)
    require(all(native.sha(formats[r]) == digest for r, digest in hashes.items()), "Format changed")
    return rows, hashes


def run(args):
    require(sys.platform == "linux", "This source and trailer audit is qualified on Linux")
    build = args.build.resolve()
    require(build.is_relative_to(native.ROOT / "out"), "Use an isolated native build")
    audit = release_inputs.audit(args.archive, build)
    plan = list(projects(audit["revision"]))
    launchers, record, proof = verify_baseline(build, args.checks, plan)
    require(release_inputs.clean_revision() == audit["revision"], "Checkout changed before compilation")
    print("Embedded sources", json.dumps(audit["embedded_sources"], sort_keys=True), flush=True)
    print("Release inputs", audit["upstream_files"], "upstream files,", len(audit["notice_inputs"]),
          "notice inputs,", len(audit["experiments"]), "separate experiments", audit["sources_sha256"], flush=True)
    out = native.destination(args.output)
    launchers["candidate"], fmt = redump(build, out, record)
    formats = {"reference": build / "formats/lualatex.fmt", "candidate": fmt}
    rows, hashes = compare(out, launchers, formats, plan)
    require(verify_baseline(build, args.checks)[1:] == (record, proof), "Baseline changed")
    report = bench.report_header(launchers, 120, "release-audit", ("bibtex", "kpsewhich"))
    report.update(audit=audit, native=record, verification=proof, formats=hashes, pairs=rows,
                  technical_checks="passed", release_authorized=False)
    require(release_inputs.clean_revision() == audit["revision"], "Checkout changed during audit")
    bench.save_report(report, out / "review.json")
    print("Release formats", hashes)
    print("Release audit", len(rows), "pairs,", sum(row["pages"] for row in rows),
          "pages, report", native.sha(out / "review.json"), "technical checks only, no release")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--checks", type=Path, default=native.ROOT / "out/twin-checks")
    parser.add_argument("--output", type=Path, default=native.ROOT / "out/review")
    try:
        run(parser.parse_args())
    except (KeyError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Release checks failed. {exc}")


if __name__ == "__main__":
    main()
