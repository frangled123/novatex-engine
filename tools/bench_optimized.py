#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Same-host Linux GCC release controls. Timing never determines pass or fail."""

import argparse
import json
from pathlib import Path
import platform
import re
import shutil
import sys
import tempfile

if __package__:
    from . import bench, bench_edits as edits, build_twins as native, check_twins
else:
    import bench
    import bench_edits as edits
    import build_twins as native
    import check_twins

require = check_twins.require


def commands(log, flags):
    """Collect actual driver invocations, without evaluating make or shell syntax."""
    compiles, links = [], []
    for line in log.splitlines():
        line = re.sub(r"^libtool: compile: +", "", line)
        if line.startswith(("gcc ", "g++ ")) and " -c " in line:
            compiles.append(line)
        elif line.startswith("./CXXLD.sh: g++ ") and " -o luahbtex " in line:
            links.append(line.removeprefix("./CXXLD.sh: "))
    require(len(links) == 1 and all(any(line.startswith(cc + " ") for line in compiles)
                                   for cc in ("gcc", "g++")), "Missing compiler or final link")
    for line in compiles + links:
        observed = {arg for arg in line.split() if arg.startswith(("-O", "-flto", "-fno-lto"))}
        require(observed == set(flags.split()), "Different compile or link optimization")
    return dict(compile=sorted(compiles), link=links[0])


def evidence(root, role, flags):
    directory = root / role
    path = directory / "build.log"
    log = path.read_text(errors="replace").replace(str(directory), "$OBJ").replace(str(root), "$BUILD")
    result = commands(log, flags)
    require(any("luahbtex-luatex.o" in line for line in result["compile"]), "Missing engine compile")
    return result, native.sha(path)


def verify(root, variant=None):
    launchers, build = check_twins.verify_install(root)
    require(build["system"] == platform.system() == "Linux" and build["arch"] == platform.machine(),
            "Requires the same Linux host architecture")
    for name in ("gcc", "g++", "make"):
        tool = shutil.which(name)
        require(tool and native.sha(Path(tool)) == build["toolchain"][name]["sha256"], "Changed " + name)
    level = build.get("optimization", "O0")
    flags = native.OPTIMIZATIONS[level]
    require(build["recipe"][0] == native.recipe(1, level)[0], "Different configured optimization")
    reference, first = evidence(root, "reference", flags)
    candidate, second = evidence(root, "candidate", flags)
    require(reference == candidate, "Unequal compiler commands")
    require(build["binaries"]["reference"]["sha256"] == build["binaries"]["candidate"]["sha256"],
            "Unpatched twins differ")
    proof = dict(optimization=level, flags=flags, build_sha256=native.sha(root / "build.json"),
                 commands=reference, commands_sha256=bench.measurements.digest(reference),
                 logs_sha256=dict(reference=first, candidate=second))
    if variant:
        trial, digest = evidence(variant, "candidate", flags)
        require(trial == reference, "Experiment differs in compiler commands")
        proof["logs_sha256"]["session"] = digest
    return launchers, build, proof


def paired(pairs, a="reference", b="candidate"):
    return {a: bench.summary([pair[a] for pair in pairs]), b: bench.summary([pair[b] for pair in pairs]),
            **bench.measurements.paired_summary((p[a], p[b]) for p in pairs)}


def isolated(root, build, scratch):
    """Give each role a separate writable TeX cache. Leave installed fonts and OS caches alone."""
    launchers = {}
    for role in native.PROGRAMS:
        dest = scratch / role
        dest.mkdir()
        (dest / "bin").mkdir()
        settings, configs = native.runtime(dest)
        require(configs == build["texmf_cnf_sha256"], "Changed TeX configuration")
        settings["TEXFORMATS"] = str(root / "formats")
        launchers[role] = str(native.wrapper(dest, role, settings, binary_root=root))
    return launchers


def sequence(root, build, scratch, number, report):
    engines = isolated(root, build, scratch)
    history = list(edits.history())
    records = []
    prior = {}
    # Seed in fresh directories twice, first with empty local caches, then with
    # those same caches. Continue editing the second project on both sides.
    for i, (step, files, changed) in enumerate([history[0], *history]):
        phase = ("first", "warm")[i] if i < 2 else "edit-" + step
        roles = list(engines)
        if (number + i) % 2:
            roles.reverse()
        if i >= 2:
            roles.insert((number + i) % 3, "clean")
        entry = dict(phase=phase, **edits.identify(files), changed_files=changed, order=roles,
                     builds={}, differences=[])
        records.append(entry)
        expected = [3, 3] if b"Midday crossing" in files["main.tex"] else [2, 2]
        evidence_rows = {}
        for role in roles:
            folder = scratch / (phase if role == "clean" else role) / ("first" if i == 0 else "project")
            folder.mkdir(parents=True, exist_ok=True)
            for key in files if role == "clean" else changed:
                (folder / key).write_bytes(files[key])
            evidence_rows[role] = []
            row = entry["builds"][role] = edits.build(engines.get(role, engines["reference"]),
                                                       folder, 120, evidence_rows[role])
            problems = edits.check_build(row, entry["revision"], expected)
            require(not problems, f"Invalid {role} {phase} {problems}")
            before = prior[role]["aux"] if role != "clean" and i >= 2 else {}
            require(row["aux_before"] == before, "Unexpected retained state")
            row["manifest_sha256"] = bench.measurements.register_inputs(folder, report["manifests"])
        rows = entry["builds"]
        for role in roles:
            if role == "reference":
                continue
            entry["differences"].extend(bench.compare(rows["reference"], rows[role],
                                                     evidence_rows["reference"], evidence_rows[role], entry))
            check_twins.check_pair(rows["reference"], rows[role], report["manifests"],
                                   build["format_sha256"], phase)
        if i:
            same = prior["reference"]["pages"] == rows["reference"]["pages"]
            require(same == (i == 1 or not changed), "Unexpected visible edit result")
        require(not entry["differences"], f"PDF differences at {phase}")
        prior = rows
    return records


def summary(sequences):
    result = {group[0]["phase"]: paired([entry["builds"] for entry in group])
              for group in zip(*sequences, strict=True)}
    for label, start in (("edits", 2), ("complete", 0)):
        pairs = []
        for sequence_rows in sequences:
            pair = {}
            for role in native.PROGRAMS:
                rows = [entry["builds"][role] for entry in sequence_rows[start:]]
                pair[role] = dict(ms=round(sum(row["ms"] for row in rows), 3),
                                  peak_rss_kib=max(row["peak_rss_kib"] for row in rows))
            pairs.append(pair)
        result[label] = paired(pairs)
    return result


def run(args):
    root = args.twins.resolve()
    paths, build, proof = verify(root, args.session.resolve() if args.session else None)
    out = native.destination(args.output)
    report = bench.report_header(paths, 120, "same-optimization")
    report.update(build=build, proof=proof, sequences=[], manifests={}, checked=False,
                  timing_scope="engine wall time, no PDF reader or setup time", speedup_claim=False)
    for file in (__file__, edits.__file__, check_twins.__file__):
        report["runner_sha256"][Path(file).name] = native.sha(Path(file))
    print("Optimization", proof["flags"], len(proof["commands"]["compile"]),
          "compiles, command digest", proof["commands_sha256"], flush=True)
    try:
        for index in range(args.runs):
            with tempfile.TemporaryDirectory(dir=out) as tmp:
                report["sequences"].append(sequence(root, build, Path(tmp), index, report))
            print("Matched cold, warm and six edits", index + 1, flush=True)
        report["summary"] = summary(report["sequences"])
        if args.session:
            # The field driver checks the patch, manager, three-way PDFs, dependency
            # invalidation and atomic publication. Aggregate complete independent traces.
            if __package__:
                from . import bench_field
            else:
                import bench_field
            complete = {name: [] for name in bench_field.PROFILES}
            for index in range(args.runs):
                folder = out / f"session-{index}"
                bench_field.run(argparse.Namespace(twins=root, session=args.session, output=folder,
                                                  runs=args.edits, warmups=0))
                for name in complete:
                    path = folder / (name + ".json")
                    data = json.loads(path.read_text())
                    require(data["checked"] and data["controls"]["fallbacks"] == 1, "Missing invalidation")
                    complete[name].append(dict(sequence=data["sequence"], preparation=data["startup"],
                                               report_sha256=native.sha(path)))
            report["session"] = {case: dict(traces=items, with_preparation_and_fallback=paired(
                [item["sequence"] for item in items], "retained", "session")) for case, items in complete.items()}
        require(verify(root, args.session.resolve() if args.session else None)[1:] == (build, proof),
                "Changed build during measurement")
        report["checked"] = True
    finally:
        bench.save_report(report, out / "performance.json")
    print("Complete engine sequences", report["summary"]["complete"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--runs", type=int, default=1, help="Independent paired sequences")
    parser.add_argument("--session", type=Path, help="Also compare an identically optimized session build")
    parser.add_argument("--edits", type=int, default=1, help="Additional readings in each session trace")
    args = parser.parse_args()
    if min(args.runs, args.edits) < 1 or (args.edits != 1 and not args.session):
        parser.error("Positive counts required, --edits applies to --session only")
    run(args)
