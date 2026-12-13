#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Separate format, font and mathematical startup observations from the speed test."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

if __package__:
    from . import bench, bench_experiment, build_twins as native, check_twins, profile_engine
else:
    import bench
    import bench_experiment
    import build_twins as native
    import check_twins
    import profile_engine

FIXTURE = native.ROOT / "benchmarks/startup"
MATH = (bench.CASES / "math.tex").read_bytes()
MIXED = (FIXTURE / "mixed.tex").read_bytes()


def changed(source, replacements):
    for anchor, replacement in replacements:
        if anchor not in source:
            raise ValueError("Missing fixture anchor")
        source = source.replace(anchor, replacement, 1)
    return source


def observed_math():
    return changed(MATH, [
        (br"\documentclass", br'\directlua{novaprobe=dofile("probe.lua")}' + b"\n" + br"\documentclass"),
        (br"\setmathfont", br"\input{symbols.tex}" + b"\n" + br"\setmathfont"),
        (br"\[", br'\directlua{novaprobe.begin("formula")}\['),
        (br"\]", br'\]\directlua{novaprobe.finish("formula")}'),
        (br"\end{document}", br"\directlua{novaprobe.report()}\end{document}"),
    ])


def alternative():
    return changed(MIXED, [
        (b"amsmath,unicode-math", b"amsmath,amssymb"),
        (br"\setmathfont{XITSMath-Regular.otf}", b""),
        (br"\symbfup", br"\boldsymbol"),
        (br"\symup", b""),
        (br"\symup", b""),
    ])


def cpu_observations(text):
    values = {}
    for line in text.splitlines():
        name, calls, elapsed = line.split()
        if name in values or not calls.isdecimal() or not elapsed.isdecimal():
            raise ValueError("Invalid probe event")
        values[name] = {"calls": int(calls), "cpu_us": int(elapsed)}
    if (set(values) != {"symbols", "formula", "font_load", "otf_parse"}
            or values["formula"]["calls"] != 1 or not values["symbols"]["calls"]
            or not values["font_load"]["calls"]
            or any(not v["calls"] and v["cpu_us"] for v in values.values())):
        raise ValueError("Incomplete or inconsistent probe events")
    return values


def glyphs(evidence, mixed=False):
    expected = "∇𝛁∂∮" + ("∫河" if mixed else "")
    seen = {}
    for page in evidence:
        for item in page["glyphs"]:
            char = item["char"]
            if char in expected:
                if char != "河" and not item["font"].startswith("XITSMath"):
                    raise RuntimeError(f"Changed math font for {char}")
                seen[char] = [item["font"], item["code"]]
    if set(seen) != set(expected):
        raise RuntimeError("Missing mathematical or mixed-script glyph")
    return seen


def isolated_launcher(out, twins, binary_root, mode):
    root = native.destination(out)
    (root / "bin").mkdir()
    settings, _ = native.runtime(twins, create=False)
    for key in ("HOME", "TEXMFCACHE", "TEXMFCONFIG", "TEXMFVAR", "XDG_CACHE_HOME"):
        path = root / Path(settings[key]).name
        path.mkdir(exist_ok=True)
        settings[key] = str(path)
    if mode == "probe":
        settings["NOVATEX_PROFILE"] = "1"
    if mode in ("off", "on"):
        settings["NOVATEX_FORMAT"] = str(int(mode == "on"))
    role = "reference" if mode == "reference" else "candidate"
    return str(native.wrapper(root, role, settings, binary_root=binary_root))


def sample(report, folder, launcher, source, mode):
    folder.mkdir()
    if mode == "probe":
        for path in ("probe.lua", "symbols.tex"):
            shutil.copyfile(FIXTURE / path, folder / path)
    row = bench.compile_document(launcher, source, folder)
    row["source_sha256"] = bench.sha(source)
    row["manifest_sha256"] = bench.measurements.register_inputs(folder, report["manifests"])
    evidence = []
    row.update(bench.fingerprint(folder / "main.pdf", 120, evidence=evidence))
    if row["passes"] != 1:
        raise RuntimeError("Startup control should need exactly one pass")
    if mode == "probe":
        profile_engine.check_sample(row, True)
        row["observations"] = cpu_observations((folder / "main.startup").read_text())
        timing = row["processes"][0]["profile"]["functions"]["load_fmt_file"]
        row["format_wall_ns"] = timing["inclusive_ns"]
    else:
        bench_experiment.check_sample("format", row, mode == "on")
    if source != alternative():
        row["observed_glyphs"] = glyphs(evidence, source == MIXED)
    return row, evidence


def verify_pair(report, reference, candidate, *, same_inputs=True):
    left, a = reference
    right, b = candidate
    failures = bench.compare(left, right, a, b, right)
    right["differences"] = failures
    if failures:
        raise RuntimeError(f"Startup PDF changed {failures}")
    if same_inputs:
        check_twins.check_pair(left, right, report["manifests"], report["build"]["format_sha256"])


def generated_difference(left, right):
    """Only the digest of a generated XITS serialization may require a second check."""
    if (left.keys() != right.keys() or len(left["files"]) != len(right["files"])
            or any(left[key] != right[key] for key in left if key != "files")):
        raise RuntimeError("Different startup read order or manifest structure")
    diffs = [(a, b) for a, b in zip(left["files"], right["files"]) if a != b]
    if len(diffs) != 1:
        raise RuntimeError("Expected one different generated cache")
    a, b = diffs[0]
    if a["name"] != "xitsmath-regular.lua" or {**a, "sha256": b["sha256"]} != b:
        raise RuntimeError("Different startup input")
    return a["sha256"], b["sha256"]


def recorded_cache(out, mode, expected):
    relative = Path("runtime-" + mode) / "cache"
    cache = out / relative
    path, = cache.rglob("xitsmath-regular.lua")
    events = (out / (mode + "-empty") / "main.fls").read_text().splitlines()
    # On macOS a temporary root under /var may resolve to /private/var.
    # Resolve the trusted root, never a replacement cache tree below it.
    if (not path.resolve().is_relative_to(out.resolve() / relative) or native.sha(path) != expected
            or events.index("OUTPUT " + str(path)) >= events.index("INPUT " + str(path))):
        raise RuntimeError("Not an output generated before its first read")
    return path


def compare_inputs(report, out, mode, condition, launcher):
    first = report["math"]["reference"][condition]
    row = report["math"][mode][condition]
    manifests, fmt = report["manifests"], report["build"]["format_sha256"]
    if condition != "empty" or first["manifest_sha256"] == row["manifest_sha256"]:
        check_twins.check_pair(first, row, manifests, fmt, condition)
        row["input_check"] = "identical"
        return
    for item in (first, row):
        check_twins.check_pair(item, item, manifests, fmt, condition)
    hashes = generated_difference(manifests[first["manifest_sha256"]], manifests[row["manifest_sha256"]])
    task = native.destination(out / ("audit-" + mode))
    for name, dest, digest in zip(("reference", mode), ("left.lua", "right.lua"), hashes):
        shutil.copyfile(recorded_cache(out, name, digest), task / dest)
        if native.sha(task / dest) != digest:
            raise RuntimeError("Generated file changed during the audit")
    shutil.copyfile(FIXTURE / "check-cache.lua", task / "check-cache.lua")
    (task / "main.tex").write_bytes(br'\directlua{dofile("check-cache.lua")}\stop')
    result = bench.run([launcher, "-draftmode", "-interaction=nonstopmode", "-halt-on-error",
                        "-no-shell-escape", "--nosocket", "main.tex"], task)
    if result.splitlines().count(b"NOVATEX_CACHE_EQUIVALENT") != 1:
        raise RuntimeError("Unverified XITS serialization")
    row["input_check"] = "different-generated-xits-identical-unpacked-graph"
    row["generated_sha256"] = hashes
    print(mode, row["input_check"], flush=True)


def check(report, out, paths, twins, profile, variant):
    baseline = None
    for mode, root in (("reference", twins), ("off", variant), ("on", variant), ("probe", profile)):
        print("Empty and populated font cache", mode, flush=True)
        launcher = isolated_launcher(out / ("runtime-" + mode), twins, root, mode)
        rows = report["math"][mode] = {}
        for condition in ("empty", "populated"):
            pair = sample(report, out / (mode + "-" + condition), launcher,
                          observed_math() if mode == "probe" else MATH, mode)
            rows[condition] = pair[0]
            if baseline is None:
                baseline = pair
            verify_pair(report, baseline, pair, same_inputs=False)
            if mode in ("off", "on"):
                compare_inputs(report, out, mode, condition, paths["reference"])
    if not report["math"]["probe"]["empty"]["observations"]["otf_parse"]["calls"]:
        raise RuntimeError("No OpenType parse in isolated first-use probe")

    print("Mixed text and differential operators", flush=True)
    original = sample(report, out / "mixed-reference", paths["reference"], MIXED, "reference")
    report["mixed"]["reference"] = original[0]
    for mode in ("default", "off", "on"):
        pair = sample(report, out / ("mixed-" + mode), paths[mode], MIXED, mode)
        report["mixed"][mode] = pair[0]
        verify_pair(report, original, pair)
    classic = sample(report, out / "alternate-reference", paths["reference"], alternative(), "reference")
    report["separate_package_control"] = classic[0]
    differences = bench.compare(original[0], classic[0], original[1], classic[1], classic[0])
    classic[0]["differences"] = differences
    if "p1 pixels" not in differences or "p1 fonts" not in differences:
        raise RuntimeError("Expected distinct font and pixel output from the alternative package")
    print("Separate package control", differences, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--profile", type=Path, default=native.ROOT / "out/profile")
    parser.add_argument("--build", type=Path, default=native.ROOT / "out/format")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    for key in ("NOVATEX_FORMAT", "NOVATEX_PROFILE", "NOVATEX_SESSION"):
        bench.ENV.pop(key, None)
    try:
        twins, profile, variant = args.twins.resolve(), args.profile.resolve(), args.build.resolve()
        profile_engine.engines(twins, profile)
        paths, _ = bench_experiment.engines(twins, variant, "format")
        out = native.destination(args.output)
        report = bench.report_header(paths, 120, "startup-controls")
        report.update(build=json.loads((twins / "build.json").read_text()),
                      experiment=json.loads((variant / "format.json").read_text()),
                      instrumentation=json.loads((profile / "profile.json").read_text()),
                      manifests={}, math={}, mixed={}, checked=False)
        for path in (Path(__file__), Path(bench_experiment.__file__), FIXTURE / "probe.lua",
                     FIXTURE / "symbols.tex", FIXTURE / "check-cache.lua"):
            report["runner_sha256"][path.name] = native.sha(path)
        try:
            check(report, out, paths, twins, profile, variant)
            profile_engine.engines(twins, profile)
            bench_experiment.engines(twins, variant, "format")
            report["checked"] = True
        finally:
            bench.save_report(report, out / "startup.json")
        print("Startup checks passed")
    except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Startup check failed. {exc}")


if __name__ == "__main__":
    main()
