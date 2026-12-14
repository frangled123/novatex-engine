#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Measure first-use math phases and test a private, verified copy of a font cache."""

import argparse
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time

if __package__:
    from . import bench, build_twins as native, check_startup as startup, check_twins
else:
    import bench
    import build_twins as native
    import check_startup as startup
    import check_twins

require = check_twins.require
PHASES = ("class", "packages", "setmathfont", "begin_document")


def instrumented():
    source = startup.observed_math()
    for name, command in zip(PHASES, (br"\documentclass{article}", br"\usepackage{amsmath,unicode-math}",
                                      br"\setmathfont{XITSMath-Regular.otf}", br"\begin{document}"), strict=True):
        source = startup.changed(source, [(command, br'\directlua{novastart=os.clock()}' + command +
                                           br'\directlua{texio.write_nl("log","NOVA_PHASE ' + name.encode() +
                                           br' "..math.floor(1000000*(os.clock()-novastart)))}')])
    return source


def phases(folder):
    data = (folder / "main.log").read_text(errors="replace")
    measures = re.findall(r"NOVA_PHASE (\w+) (\d+)", data)
    require([name for name, _ in measures] == list(PHASES), "Missing or repeated phase")
    return dict(outer_cpu_us={k: int(value) for k, value in measures},
                nested=startup.cpu_observations((folder / "main.startup").read_text()))


def measure(folder, launcher, report, *, probe=False, source=startup.MATH):
    folder.mkdir()
    if probe:
        source = instrumented()
        for item in ("probe.lua", "symbols.tex"):
            shutil.copyfile(startup.FIXTURE / item, folder / item)
    row = bench.compile_document(launcher, source, folder)
    row.update(source_sha256=bench.sha(source),
               manifest_sha256=bench.measurements.register_inputs(folder, report["manifests"]))
    evidence = []
    row.update(bench.fingerprint(folder / "main.pdf", 120, evidence=evidence))
    row["observed_glyphs"] = startup.glyphs(evidence)
    require(row["passes"] == 1, "Unexpected startup rerun")
    if probe:
        row["phases"] = phases(folder)
        print("First use", folder.name, row["phases"], flush=True)
    return row, evidence


def profile(out, twins, report):
    launcher = startup.isolated_launcher(out / "probe", twins, twins, "reference")
    for label in ("empty", "populated"):
        row, evidence = measure(out / ("probe-" + label), launcher, report, probe=True)
        report["probe"][label] = row
        if label == "empty":
            require(row["phases"]["nested"]["otf_parse"]["calls"] > 0, "Missing cold font parse")
            original = (row, evidence)
        else:
            startup.verify_pair(report, original, (row, evidence), same_inputs=False)
    return original


def inventory(cache):
    require(cache.is_dir() and not cache.is_symlink(), "Missing private cache")
    files = {}
    for path in sorted(cache.rglob("*")):
        require(not path.is_symlink(), "Cache link")
        if path.is_dir():
            continue
        require(path.is_file(), "Non-file cache entry")
        files[path.relative_to(cache).as_posix()] = native.sha(path)
    return files


def dependencies(project, runtime):
    # Bind to the inputs observed while the font database was created, including
    # the other fonts scanned. Keep installation paths in memory only.
    paths = set()
    for line in (project / "main.fls").read_text(errors="replace").splitlines():
        if not line.startswith("INPUT "):
            continue
        path = (project / line[6:]).absolute()
        if path.is_relative_to(project) or path.is_relative_to(runtime):
            continue
        if path.is_file():
            paths.add(path)
    require(any(p.name.lower() == "xitsmath-regular.otf" for p in paths)
            and any(p.suffix == ".fmt" for p in paths), "Incomplete font seed inputs")
    return {path: native.sha(path) for path in paths}


def directories(deps):
    # Detect additions as well as changes to recorded files.
    parents = {path.parent for path in deps if path.suffix.lower() in {".otf", ".ttf", ".ttc"}}
    return {d: sorted(p.name for p in d.iterdir()) for d in parents}


def install_cache(staged, dest):
    if sys.platform != "win32":
        staged.replace(dest)
        return
    # Windows cannot replace an existing directory. This is a private empty
    # placeholder, and no TeX process can start before restore returns.
    dest.rmdir()
    try:
        staged.rename(dest)
    except OSError:
        dest.mkdir()
        raise


class Seed:
    """One process, one trusted test project. Never read a supplied cache manifest."""

    def __init__(self, cache, deps, context):
        self.cache = cache
        self.expected = inventory(cache)
        self.deps = dict(deps)
        self.dirs = directories(deps)
        self.context = context
        self.env = bench.ENV.copy()

    def restore(self, dest, context, enabled=False):
        if not enabled:
            return "disabled"
        if self.env != bench.ENV or self.context != context:
            return "context-changed"
        require(dest.is_dir() and not dest.is_symlink() and not any(dest.iterdir()), "Expected empty cache")
        try:
            if (self.dirs != directories(self.deps) or
                    any(not p.is_file() or native.sha(p) != sha for p, sha in self.deps.items())):
                return "dependency-changed"
            if not self.expected or inventory(self.cache) != self.expected:
                return "cache-changed"
            # Populate a sibling, verify the actual copied bytes, then install.
            # A failed copy must never become executable Lua input.
            with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                staged = Path(tmp) / "copy"
                shutil.copytree(self.cache, staged, symlinks=True)
                if inventory(staged) != self.expected:
                    return "copy-changed"
                install_cache(staged, dest)
        except (OSError, ValueError):
            return "unavailable"
        return "hit"


def context(twins, source):
    _, build = check_twins.verify_install(twins)
    _, configs = native.runtime(twins, create=False)
    return bench.measurements.digest([native.sha(twins / "build.json"), build["format_sha256"],
                                      configs, bench.sha(source)])


def elapsed(start):
    return round((time.perf_counter_ns() - start) / 1e6, 3)


def experiment(out, twins, report, enabled):
    original = profile(out, twins, report)
    reference = startup.isolated_launcher(out / "reference", twins, twins, "reference")
    plain = measure(out / "plain", reference, report)
    startup.verify_pair(report, original, plain, same_inputs=False)
    report["plain"] = plain[0]
    if not enabled:
        dest = out / "runtime-disabled"
        launcher = startup.isolated_launcher(dest, twins, twins, "candidate")
        pair = measure(out / "project-disabled", launcher, report)
        startup.verify_pair(report, plain, pair, same_inputs=False)
        report["cases"]["disabled"] = dict(pair[0], decision="disabled")
        return
    start = time.perf_counter_ns()
    runtime = out / "prepare"
    launcher = startup.isolated_launcher(runtime, twins, twins, "candidate")
    prepared = measure(out / "prepare-project", launcher, report)
    startup.verify_pair(report, plain, prepared, same_inputs=False)
    deps = dependencies(out / "prepare-project", runtime)
    seed = Seed(runtime / "cache", deps, context(twins, startup.MATH))
    report["prepare"] = dict(total_ms=elapsed(start), build=prepared[0], dependencies=len(deps),
                             files=seed.expected, context=seed.context,
                             bytes=sum((seed.cache / name).stat().st_size for name in seed.expected))
    require(any(name.endswith("xitsmath-regular.luc") for name in seed.expected), "No XITS cache")
    for mode in ("disabled", "hit", "context-changed", "cache-changed"):
        dest = out / ("runtime-" + mode)
        launcher = startup.isolated_launcher(dest, twins, twins, "candidate")
        if mode == "cache-changed":
            # Damage only this test's private copy, after recording its digest.
            path, = seed.cache.rglob("xitsmath-regular.luc")
            path.write_bytes(b"damaged font cache")
        source = startup.MATH + b"% different source" if mode == "context-changed" else startup.MATH
        start = time.perf_counter_ns()
        result = seed.restore(dest / "cache", context(twins, source), enabled=mode != "disabled")
        setup_ms = elapsed(start)
        require(result == mode, f"Unexpected font cache decision {result}")
        if result != "hit":
            require(not inventory(dest / "cache"), "Fallback inherited cached data")
        folder = out / ("project-" + mode)
        pair = measure(folder, launcher, report, source=source)
        startup.verify_pair(report, plain, pair, same_inputs=False)
        row = pair[0]
        row.update(decision=result, validation_and_copy_ms=setup_ms, total_ms=round(setup_ms + row["ms"], 3))
        report["cases"][mode] = row
        recorded = (folder / "main.fls").read_text(errors="replace").splitlines()
        require(not any(str(runtime) + "/" in line for line in recorded), "Shared preparation directory")
        if mode == "hit":
            loaded = [line for line in recorded if line.startswith("INPUT ") and
                      line.lower().endswith("xitsmath-regular.luc")]
            require(loaded and all(Path(line[6:]).is_relative_to(dest / "cache") for line in loaded),
                    "No verified private XITS bytecode read")
            require(inventory(seed.cache) == seed.expected, "Shared mutable font cache")
        print("Font cache", mode, row["passes"], "passes", setup_ms, "ms setup", row["ms"], "ms build", flush=True)


def run(args):
    twins = args.twins.resolve()
    paths, build = check_twins.verify_install(twins)
    out = native.destination(args.output)
    report = bench.report_header(paths, 120, "first-use-fonts")
    report.update(build=build, enabled=args.prime, probe={}, cases={}, manifests={}, checked=False)
    for path in (Path(__file__), Path(startup.__file__), startup.FIXTURE / "probe.lua",
                 startup.FIXTURE / "symbols.tex"):
        report["runner_sha256"][path.name] = native.sha(path)
    try:
        experiment(out, twins, report, args.prime)
        require(check_twins.verify_install(twins)[1] == build, "Changed engine during test")
        report["checked"] = True
    finally:
        bench.save_report(report, out / "first-use.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prime", action="store_true", help="Exercise the private font cache and invalidation")
    run(parser.parse_args())
