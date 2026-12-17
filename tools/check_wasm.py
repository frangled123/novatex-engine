#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compare browser INITEX and LuaLaTeX with fresh same-host native references."""

import argparse
import base64
import json
import math
from pathlib import Path
import re
import subprocess
import sys

if __package__:
    from . import bench, bench_edits, browser_host, build_twins as native, check_twins, mactex
else:
    import bench
    import bench_edits
    import browser_host
    import build_twins as native
    import check_twins
    import mactex

FIXTURE = native.ROOT / "benchmarks/wasm"
ARGS = ["--ini", "--utc", "--no-shell-escape", "--nosocket", "-recorder", "-halt-on-error",
        "-file-line-error", "-interaction=nonstopmode", "main.tex"]
CASES = ("first", "edit", "error", "retry", "cancel", "cached", "repaired")
LIMIT = 64 * 1024 * 1024
ARTICLE_ARGS = ["--utc", "--progname=lualatex", "--fmt=lualatex", *ARGS[2:]]
ERROR = "./station.tex:2: Undefined control sequence."
CONTEXT = r"l.2 \UnknownStation"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def font_path(name, mac_root):
    if mac_root is not None:
        return mactex.font(name, mac_root)
    return Path(subprocess.check_output(["kpsewhich", name], text=True, timeout=15).strip())


def inputs(mac_root=None):
    files = {name: (FIXTURE / name).read_bytes() for name in ("main.tex", "station.tex", "texmf.cnf")}
    for name in ("cmr10.tfm", "cmr10.pfb"):
        path = font_path(name, mac_root)
        require(path.name == name and path.is_file(), f"Missing font {name}")
        files[name] = path.read_bytes()
    files["pdftex.map"] = b"cmr10 CMR10 <cmr10.pfb\n"
    return files


def variants(files):
    original = files["station.tex"].decode()
    require(original.count("{64}") == 1, "Missing station reading")
    edited = original.replace("{64}", "{71}")
    return dict(edit=edited, retry=edited, error=original + "\\UnknownStation\n",
                cancel=original + r'''\directlua{
  texio.write_nl("term and log", "NV13-CANCEL")
  texio.write_nl("term and log", "waiting")
  local deadline = os.clock() + 10
  while os.clock() < deadline do end
}
''')


def inspect(folder, kind, code, log, *, article=False, survey=False, reading=None, station="Brook"):
    pdf = folder / "main.pdf"
    require("LuaHBTeX, Version 1.24.0" in log and ("LaTeX2e" if article else "(INITEX)") in log,
            "Wrong engine banner")
    if kind == "error":
        require(code == 1 and not pdf.exists() and log.count(ERROR) == 1 and log.count(CONTEXT) == 1,
                "Incorrect external-file failure")
        return dict(diagnostic=ERROR, context=CONTEXT, exit=code)
    markers = ("article.cls", "lmroman10-regular.otf") if article else ("NV13-START-Brook", "NV13-DONE-Brook")
    require(code == 0 and all(mark in log for mark in markers) and
            (article or all(log.count(mark) == 1 for mark in markers)) and
            log.index(markers[0]) < log.rindex(markers[1]) and "reverting to OT1" not in log and
            not bench.BAD.search(log) and not bench.REPEAT.search(log),
            f"Incomplete Lua or TeX output for {kind}")
    result = bench.fingerprint(pdf, 120, include_words=True)
    words = [" ".join(page.pop("words")) for page in result["pages"]]
    if reading is None:
        reading = 71 if kind in ("edit", "retry") else 64
    expected = [f"The gauge at {station} reads {reading} centimetres.", f"Second reading for {station} confirmed."]
    if survey:
        require(len(words) == 2 and expected[0] in words[0] and expected[1] in words[1]
                and "潮位观测记录" in words[0].replace(" ", "") and "复核水尺读数" in words[1].replace(" ", "")
                and all(symbol in words[0] for symbol in ("∇", "𝛁", "𝜕")), "Wrong survey or math text")
        require({"FandolSong-Regular", "XITSMath-Regular"} <= set(result["pages"][0]["fonts"])
                and "tikz.sty" in log, "Missing survey fonts or TikZ")
        return dict(result, exit=code)
    if article:
        expected = [text + " " + str(page) for page, text in enumerate(expected, 1)]
    require(words == expected, "Wrong station revision or printed page number")
    return dict(result, exit=code)


def references(root, engine, files, changes):
    rows = {}
    for key in ("first", "edit", "error"):
        folder = root / key
        folder.mkdir()
        sources = dict(files)
        if key in changes:
            sources["station.tex"] = changes[key].encode()
        for name, data in sources.items():
            (folder / name).write_bytes(data)
        times = []
        result = bench.measurements.timed_process([engine, *ARGS], folder,
                                                  dict(bench.ENV, TEXMFCNF="."), times)
        log = (folder / "main.log").read_text(errors="replace")
        row = inspect(folder, key, result.returncode, log)
        rows[key] = dict(row, process=times[0], **bench_edits.identify(sources))
    return rows


def format_resources(recorders, mac_root=None):
    # Only the installed, public TeX trees. Never serve a directory, compiled
    # Lua cache, native .fmt, user input path or an arbitrary recorder entry.
    resources = {}
    for recorder in recorders:
        for line in recorder.read_text().splitlines():
            if not line.startswith("INPUT "):
                continue
            path = Path(line[6:])
            if not path.is_absolute() or ".." in path.parts:
                continue
            if not re.fullmatch(r"[\w.+-]+\.(?:ini|tex|ltx|cfg|fd|tfm|txt|dat|def|lua|clo|cls|sty)", path.name):
                continue
            if mac_root is not None:
                if not mactex.allowed(path, mac_root):
                    continue
            elif not ("texmf-dist" in path.parts or {"texmf", "lib"} <= set(path.parts)
                      or {"texmf", "share"} <= set(path.parts)):
                continue
            require(path.stat().st_size <= 16 * 1024 * 1024, "Unexpectedly large TeX resource")
            content = path.read_bytes()
            require(resources.setdefault(path.name, content) == content, "Ambiguous TeX input basename")
    if mac_root is not None:
        require(mactex.PUBLIC.keys() <= resources.keys(), "Missing recorded MacTeX public configuration")
    for style in ("regular", "bold", "italic"):
        name = f"lmroman10-{style}.otf"
        path = font_path(name, mac_root)
        require(path.name == name and path.is_file(), f"Missing Latin Modern {style}")
        resources[name] = path.read_bytes()
    require({"lualatex.ini", "latex.ltx", "article.cls", "luaotfload-main.lua"} <= resources.keys(),
            "Incomplete format inputs")
    return resources


def article_case(folder, twins, launcher, files, changes, *, survey=False, mac_root=None):
    folder.mkdir()
    source = (FIXTURE / ("survey.tex" if survey else "article.tex")).read_bytes()
    refs = {}
    for key in ("first", "edit"):
        dest = folder / key
        dest.mkdir()
        station = changes[key].encode() if key in changes else files["station.tex"]
        sources = {"main.tex": source, "station.tex": station}
        for name, data in sources.items():
            (dest / name).write_bytes(data)
        samples = []
        # Long installation prefixes can split lmroman10-regular.otf in the
        # native log. Keep the existing ordered, complete marker check.
        env = dict(bench.ENV, max_print_line="1024")
        result = bench.measurements.timed_process([launcher, "--utc", *ARGS[2:]], dest, env, samples)
        row = inspect(dest, key, result.returncode, (dest / "main.log").read_text(), article=True, survey=survey)
        refs[key] = dict(row, process=samples[0], **bench_edits.identify(sources))
    resources = format_resources([twins / "formats/lualatex.fls", folder / "first/main.fls"], mac_root)
    require(not {"main.tex", "station.tex", "texmf.cnf", "lualatex.fmt"} & resources.keys(),
            "Resource conflicts with a project file")
    files = dict(files, **resources)
    files["main.tex"] = source
    files["texmf.cnf"] += (FIXTURE / "format.cnf").read_bytes()
    if survey:
        files["texmf.cnf"] += (FIXTURE / "survey.cnf").read_bytes()
        for name in ("FandolSong-Regular.otf", "XITSMath-Regular.otf"):
            font = font_path(name, mac_root)
            require(font.is_file() and font.name == name and 0 < font.stat().st_size <= 16 * 1024 * 1024,
                    f"Missing or invalid survey font {name}")
            files[name] = font.read_bytes()
        require(refs["first"]["pages"][0]["pixels"] != refs["edit"]["pages"][0]["pixels"]
                and refs["first"]["pages"][1] == refs["edit"]["pages"][1], "Wrong survey reflow")
    return refs, files


def check_loads(data, assets, article=False, survey=False):
    rows = data["loads"]
    requests = data["requests"]
    count = len(assets)
    damaged = "XITSMath-Regular.otf" if survey else "station.tex"
    expected = [(0, sum(map(len, assets.values())), 0)]
    if not article:
        expected.append((count, 0, 0))
    if survey or not article:
        expected.append((count - 1, len(assets[damaged]), 1))
    observed = [(r["hits"], r["downloaded"], r["repaired"]) for r in rows]
    # Diagnose the observed transfers only. Never try to identify a browsing mode.
    workers = len(expected)
    if (workers > 1 and observed == [expected[0]] * workers and requests.get("worker.js") == workers
            and all(requests.get(name) == workers for name in assets)):
        raise RuntimeError(f"No cross-Worker cache reuse. All {workers} Workers downloaded "
                           f"{expected[0][1]} bytes each with zero hits and zero repairs. "
                           f"The server received {workers} requests per asset. {browser_host.CACHE_HINT}")
    require(observed == expected, "Unexpected network, cache or corruption recovery. "
            f"Expected (hits, downloaded, repaired) {expected}, observed {observed}")
    for name in assets:
        require(requests.get(name) == (2 if (survey or not article) and name == damaged else 1),
                f"Browser and server transfer counts disagree for {name}")
    require(requests.get("worker.js") == workers, "Wrong worker count")


def check_memory(row):
    require(row["memory_bytes"] == LIMIT and row["growth_refused"] is True, "Wrong linear memory limit")
    if row["kind"] == "retry":
        require(row["copy_bytes"] == 0 and row["copy_ms"] is None and row["fallback"] == "copy-budget",
                "Expected full rebuild without copying")
    else:
        require(row["copy_bytes"] == LIMIT and row["fallback"] is None and
                math.isfinite(row["copy_ms"]) and row["copy_ms"] >= 0, "Incomplete memory-copy evidence")


def check_instances(data, reuse):
    """Count explicit JS compilations, with a fresh instance after every edit."""
    for load in data["loads"]:
        ms = load["module_ms"]
        require(load["compilations"] == int(reuse) and
                ((isinstance(ms, (float, int)) and math.isfinite(ms) and ms >= 0) if reuse else ms is None),
                "Wrong module preparation count or time")
    worker, serial = 1, 0
    rss = data["process_rss"]
    for row in data["rows"]:
        require(row["worker"] == worker, "Unexpected Worker handoff")
        # Align the client clock approximately with the config response. Short
        # runs may have no 200 ms process-tree samples. Never substitute heap size.
        if "config_ms" in rss:
            end = rss["config_ms"] + row["end_ms"]
            values = [s["rss_sum_kib"] for s in rss["samples"] if s["rss_sum_kib"] is not None
                      and end - row["elapsed_ms"] <= s["ms"] <= end]
            row["sampled_rss_sum_max_kib"] = max(values, default=None)
        if row["kind"] != "cancel":
            serial += 1
            require(row["instance"] == serial and row["from_module"] is reuse,
                    "Wrong instance or module reuse")
        if row["kind"] in ("cancel", "cached"):
            worker, serial = worker + 1, 0
    require(worker == len(data["loads"]), "Wrong number of Worker loads")


def verify_browser(folder, data, reference, assets, *, article=False, survey=False, mib=512,
                   reuse=False, repeat=False):
    require(not survey or (article and mib in (192, 320, 512)), "Invalid survey limit")
    check_loads(data, assets, article, survey)
    expected = ["format", "first", "edit"] if article else list(CASES)
    if repeat:
        pos = expected.index("edit") + 1
        expected[pos:pos] = ["first", "edit"]
    if survey:
        expected.extend(("cancel", "format", "repaired"))
    require([row["kind"] for row in data["rows"]] == expected, "Wrong worker sequence")
    files = sorted(name for name in assets if not name.startswith("engine."))
    earlier = {}
    current_format = None
    seen = set()
    for row in data["rows"]:
        key = row["kind"]
        if key == "cancel":
            require(row.get("running") and row.get("cancelled") and not row.get("pdf"),
                    "A cancelled worker completed")
            continue
        if article:
            require(row["memory_bytes"] == (mib if survey else 192) * 1024**2 and row["growth_refused"]
                    and row["copy_bytes"] == 0,
                    "Unexpected article memory budget")
        if key == "format":
            files = sorted(name for name in assets if not name.startswith("engine."))
        if not article:
            check_memory(row)
        require(row["names"] == files, "Virtual filesystem leaked between builds")
        suffix = ("-retry" if key == "format" else "-again") if key in seen else ""
        seen.add(key)
        dest = folder / (key + suffix)
        dest.mkdir()
        encoded = row.pop("pdf")
        if encoded:
            (dest / "main.pdf").write_bytes(base64.b64decode(encoded, validate=True))
        log = row.pop("log")
        (dest / "main.log").write_text(log)
        if key == "format":
            require(row["code"] == 0 and not encoded and row["format_bytes"] > 0 and
                    "Beginning to dump on file lualatex.fmt" in log, "Missing browser format")
            files = sorted([*files, "lualatex.fmt"])
            current_format = row["format_sha256"]
            require(re.fullmatch("[0-9a-f]{64}", current_format), "Wrong format digest")
            continue
        if article:
            require(row["format_sha256"] == current_format, "Browser format changed")
        result = inspect(dest, key, row["code"], log, article=article, survey=survey)
        ref = reference[{"retry": "edit", "cached": "first", "repaired": "first"}.get(key, key)]
        row.update(result=result, revision=ref["revision"])
        if key == "error":
            require(result["diagnostic"] == ref["diagnostic"], "Changed diagnostic")
            continue
        row["differences"] = bench.differences(ref, result)
        row["same_bytes"] = ref["pdf_sha256"] == result["pdf_sha256"]
        require(not row["differences"], f"Browser PDF mismatch {key} {row['differences']}")
        require(earlier.setdefault(row["revision"], result["pdf_sha256"]) == result["pdf_sha256"],
                "Browser output changed on repeated revision")
    check_instances(data, reuse)


def validate_build(root):
    build = json.loads((root / "wasm.json").read_text())
    require(build["upstream"] == json.loads(native.PIN.read_text()), "Wrong WASM upstream")
    require(build["builder_sha256"] == native.sha(Path(__file__).with_name("build_wasm.py")),
            "Rebuild the Worker with this recipe")
    names = ["engine.js", "engine.wasm", "format.js", "format.wasm", "survey.js", "survey.wasm"]
    if build.get("compact"):
        names.extend(("compact.js", "compact.wasm"))
    assets = {name: (root / name).read_bytes() for name in names}
    require(build["assets"] == {name: bench.sha(data) for name, data in assets.items()},
            "Changed Worker bundle")
    return build, assets


def exercise(root, report, args, case, programs, reference, files, changes):
    survey = case in ("survey", "compact", "floor")
    article = case == "article" or survey
    prefix = {"initex": "engine", "article": "format", "survey": "survey",
              "compact": "compact", "floor": "format"}[case]
    mib = {"compact": 320, "floor": 192}.get(case, 512)
    bundle = {**files, **{"engine." + ext: programs[prefix + "." + ext] for ext in ("js", "wasm")}}
    config = dict(manifest={k: bench.sha(v) for k, v in bundle.items()},
                  reuseModule=args.reuse_module, repeat=args.repeat,
                  args=ARTICLE_ARGS if article else ARGS, variants=changes, survey=survey, surveyMiB=mib)
    if article:
        config["formatArgs"] = ["--utc", *native.FORMAT_ARGS]
    server = browser_host.resources(bundle, config)
    record = report[case] = dict(reference=reference, browsers={}, args=config["args"],
                                 format_args=config.get("formatArgs"),
                                 resources={k: dict(bytes=len(v), sha256=bench.sha(v))
                                            for k, v in bundle.items()})
    print("Native", case, [(k, r["process"]["ms"], r["process"]["peak_rss_kib"])
                          for k, r in reference.items()], flush=True)
    for name in ("chromium", "firefox", "safari"):
        requested = getattr(args, name, None)
        if not requested:
            record["browsers"][name] = {"status": "not-requested"}
            continue
        if name == "safari":
            binary = None
            version = browser_host.safari_version()
        else:
            binary = bench.executable(requested)
            version = subprocess.check_output([binary, "--version"], text=True, timeout=15).strip()
        print("Browser", case, name, version, flush=True)
        folder = root / name
        folder.mkdir()
        row = record["browsers"][name] = dict(version=version, status="failed")
        try:
            data = row["result"] = browser_host.exercise(folder, name, binary, server)
        except browser_host.WorkerOOM as error:
            if case not in ("floor", "compact"):
                raise
            row.update(status="oom", limit_mib=mib, retry="survey", process_rss=error.measurements)
            print("Survey retry", name, mib, "OOM, requires a new 512 MiB Worker", flush=True)
            continue
        try:
            verify_browser(folder, data, reference, bundle, article=article, survey=survey, mib=mib,
                           reuse=args.reuse_module, repeat=args.repeat)
        except RuntimeError as error:
            row["error"] = str(error)
            raise
        row.update(status="passed")
        print("Browser sampled summed RSS KiB", case, name, data["process_rss"]["sampled_max_rss_sum_kib"],
              flush=True)
        print("Browser assets", case, name, json.dumps(data["loads"]), flush=True)
        for sample in data["rows"]:
            print("Browser trial", case, name, sample["kind"],
                  json.dumps({key: value for key, value in sample.items()
                              if key not in ("names", "result", "revision")}), flush=True)


def verify_recovery(report):
    for case in ("floor", "compact"):
        for name, row in report.get(case, {}).get("browsers", {}).items():
            if row["status"] == "oom":
                require(report["survey"]["browsers"][name]["status"] == "passed", "Missing OOM recovery")
                row["recovered"] = True


def run(args):
    wasm = args.wasm.resolve()
    twins = args.twins.resolve()
    launchers, baseline = check_twins.verify_install(twins)
    engine = str(twins / "bin/luahbtex")
    build, programs = validate_build(wasm)
    root = native.destination(args.output)
    mac_root = mactex.installation() if sys.platform == "darwin" else None
    files = inputs(mac_root)
    changes = variants(files)
    report = bench.report_header({"reference": engine}, 120, "browser-wasm32")
    report.update(build=build, baseline=baseline, checked=False, reuse_module=args.reuse_module,
                  repeat=args.repeat)
    for p in (Path(__file__), Path(browser_host.__file__), Path(browser_host.live_rss.__file__),
              Path(mactex.__file__), browser_host.SCRIPTS / "client.js",
              browser_host.SCRIPTS / "worker.js"):
        report["runner_sha256"][p.name] = native.sha(p)
    try:
        simple, article = root / "initex", root / "article"
        simple.mkdir()
        reference = references(simple, engine, files, changes)
        exercise(simple, report, args, "initex", programs, reference, files, changes)
        refs, assets = article_case(article, twins, launchers["reference"], files, changes, mac_root=mac_root)
        exercise(article, report, args, "article", programs, refs, assets, changes)
        survey = root / "survey"
        refs, assets = article_case(survey, twins, launchers["reference"], files, changes,
                                    survey=True, mac_root=mac_root)
        for case in ("floor", "compact"):
            if getattr(args, case, False):
                require(case != "compact" or build.get("compact"), "Rebuild with --compact first")
                (root / case).mkdir()
                exercise(root / case, report, args, case, programs, refs, assets, changes)
        # Always repeat from a fresh profile at the established bound. Only
        # this fully validated run can complete a failed lower-budget trial.
        exercise(survey, report, args, "survey", programs, refs, assets, changes)
        verify_recovery(report)
        check_twins.verify_install(twins)
        report["checked"] = True
    finally:
        bench.save_report(report, root / "browser.json")
    print("Verified browser INITEX, local LuaLaTeX, Chinese, XITS and TikZ. Session restore unsupported.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wasm", type=Path, default=native.ROOT / "out/wasm")
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--chromium", help="Chromium or Chrome executable")
    parser.add_argument("--firefox", help="Firefox executable")
    parser.add_argument("--safari", action="store_true",
                        help="Open each printed loopback URL manually in a separate regular Safari window")
    parser.add_argument("--compact", action="store_true", help="Also check the 320 MiB survey")
    parser.add_argument("--reuse-module", action="store_true", help="Compile once per Worker, instantiate per run")
    parser.add_argument("--repeat", action="store_true", help="Add an undo and redo before error and recovery")
    parser.add_argument("--floor", action="store_true", help="Try the survey at 192 MiB before the 512 MiB control")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.safari and sys.platform != "darwin":
        parser.error("--safari requires local macOS Safari")
    if not args.chromium and not args.firefox and not args.safari:
        parser.error("Specify a local browser")
    try:
        run(args)
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(f"Browser qualification failed. {exc}")


if __name__ == "__main__":
    main()
