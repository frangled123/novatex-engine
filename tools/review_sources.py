# SPDX-License-Identifier: GPL-2.0-or-later
"""Bind release projects and Rust literals to the reviewed Git tree and actual recorder inputs."""

import hashlib
from pathlib import Path
import re
import subprocess

if __package__:
    from . import bench, bench_edits as edits
else:
    import bench
    import bench_edits as edits


def require(condition, message):
    if not condition:
        raise ValueError(message)


def tracked(root, revision):
    listing = subprocess.check_output(
        ["git", "ls-tree", "-rz", revision, "--", "benchmarks", "engine/session.rs"], cwd=root)
    blobs = {}
    for row in listing.decode().split("\0")[:-1]:
        info, path = row.split("\t", 1)
        if path.endswith((".tex", ".bib", ".rs")):
            mode, kind, oid = info.split()
            require(kind == "blob" and mode.startswith("100"), f"Unexpected source type {path}")
            blobs[path] = oid
    return blobs


def snapshot(root, revision="HEAD"):
    """Read once, checking actual bytes even with assume-unchanged or ignored files."""
    blobs = tracked(root, revision)
    actual = {"engine/session.rs"}
    for path in (root / "benchmarks").rglob("*"):
        require(not path.is_symlink(), f"Unexpected benchmark link {path.name}")
        if path.suffix.lower() in (".tex", ".bib"):
            actual.add(path.relative_to(root).as_posix())
    require(actual == blobs.keys(), f"Unreviewed source set {sorted(actual ^ blobs.keys())}")
    sources = {}
    for key, oid in blobs.items():
        path = root / key
        require(path.is_file() and not path.is_symlink() and not path.parent.is_symlink(),
                f"Missing or linked source {key}")
        data = path.read_bytes()
        header = f"blob {len(data)}\0".encode()
        algorithm = "sha256" if len(oid) == 64 else "sha1"
        require(hashlib.new(algorithm, header + data, usedforsecurity=False).hexdigest() == oid,
                f"Changed source {key}")
        sources[key] = data
    return sources


def embedded(sources):
    # Accept only the reviewed literal form. Reject computed paths and omissions.
    rust = sources["engine/session.rs"].decode()
    macro = r"\binclude_(?:bytes|str)\s*!"
    paths = re.findall(macro + r'\s*\(\s*"\.\./(benchmarks/[\w/-]+\.tex)"\s*\)', rust)
    expected = {p for p in sources if p.startswith(("benchmarks/session/", "benchmarks/history/",
                                                    "benchmarks/field/")) and p.endswith(".tex")}
    require(paths and len(paths) == len(re.findall(macro, rust)) and set(paths) == expected,
            "Unreviewed or missing embedded source")
    return {p: bench.sha(sources[p]) for p in sorted(expected)}


def projects(sources):
    # bench.NAMES is cached at import time. Neither that list nor a fresh glob
    # authorizes any extra case, even if a matching stale report is present.
    approved = ["cjk", "core", "drawing", "lua", "math", "refs"]
    require(bench.SUITES == {"all": approved, "extended": ["long", "bibliography", "effects"],
                             "semantics": ["symbols", "table"]} and
            sorted(Path(p).stem for p in sources if p.startswith("benchmarks/cases/")) == approved,
            "Unreviewed benchmark selection")
    for suite, names in bench.SUITES.items():
        base = bench.WORKLOADS if suite == "extended" else bench.CASES
        for name in names:
            source = bench.SEMANTICS.get(name, base / (name + ".tex"))
            files = {"main.tex": sources[source.relative_to(bench.ROOT).as_posix()]}
            if name == "bibliography":
                files["sources.bib"] = sources["benchmarks/workloads/sources.bib"]
            yield name, files, None
    history = list(edits.history())
    require(history[0][1] == {p: sources["benchmarks/edits/" + p] for p in edits.FILES},
            "Edit seed changed during audit")
    yield from history


def check_sample(sample, manifests, hashes):
    key = sample["manifest_sha256"]
    manifest = manifests[key]
    files = [(f["name"], f["sha256"]) for f in manifest["files"] if f["scope"] == "project"]
    require(bench.measurements.digest(manifest) == key and sorted(files) == sorted(hashes.items()),
            "Stale recorded project inputs")


def check_report(report, suite, plan):
    if suite != "edits":
        cases = report["cases"]
        require([c["case"] for c in cases] == bench.SUITES[suite], f"Incomplete cases for {suite}")
        files = {name: data for name, data, changed in plan if changed is None}
        for case in cases:
            hashes = edits.identify(files[case["case"]])["source_sha256"]
            require(not case["failures"] and case["source_sha256"] == hashes["main.tex"],
                    f"Stale case {case['case']}")
            for role in ("reference", "candidate"):
                result = case["results"][role]
                require(result["samples"] and result["warmup_samples"], "Missing native samples")
                for sample in result["warmup_samples"] + result["samples"]:
                    check_sample(sample, case["manifests"], hashes)
        return

    expected = [row for row in plan if row[2] is not None]
    require(report["runs"] and report["only"] is None, "Missing full edit runs")
    for trace in report["warmups"] + report["runs"]:
        previous = None
        for entry, (name, data, changed) in zip([trace["seed"], *trace["steps"]], expected, strict=True):
            identity = edits.identify(data)
            require(entry["step"] == name and entry["changed_files"] == changed and not entry["failures"]
                    and entry.get("previous_revision") == previous
                    and all(entry[k] == v for k, v in identity.items()), f"Stale edit {name}")
            previous = identity["revision"]
            roles = {"retained"} if name == "seed" else {"retained", "clean"}
            require(entry["builds"].keys() == roles, f"Missing builds for {name}")
            for sample in entry["builds"].values():
                require(sample["revision"] == previous, f"Wrong build revision for {name}")
                check_sample(sample, report["manifests"], identity["source_sha256"])
