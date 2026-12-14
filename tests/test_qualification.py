# SPDX-License-Identifier: GPL-2.0-or-later
"""Independent failure controls for native and browser qualification."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import bench, build_wasm, check_limits, check_wasm as wasm


class NativeQualification(unittest.TestCase):
    def test_unicode_replace_reports_observed_aliasing(self):
        with tempfile.TemporaryDirectory() as temp:
            observed = check_limits.filesystem(Path(temp) / "private")
            self.assertTrue(observed["replace"])
            self.assertIsInstance(observed["case_alias"], bool)
            self.assertIsInstance(observed["normalization_alias"], bool)

    def test_stale_cancellation_signal(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "ready").write_bytes(b"waiting")
            with patch.object(subprocess, "Popen", side_effect=AssertionError), \
                    self.assertRaisesRegex(RuntimeError, "Stale"):
                check_limits.cancel(root, "engine")

    def test_unrelated_error_or_partial_pdf_is_not_a_limit_result(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "main.aux").write_bytes(b"partial")
            for message in (b"unknown", b"bufsize=4096"):
                if message.startswith(b"bufsize"):
                    (root / "main.pdf").write_bytes(b"stale")
                result = subprocess.CompletedProcess([], 1, message, b"")
                with patch.object(bench.measurements, "timed_process", return_value=result), \
                        self.assertRaisesRegex(RuntimeError, "buffer"):
                    check_limits.small_buffer(root, "engine")


class BrowserQualification(unittest.TestCase):
    def test_stage_zlib_before_configuring_dependents_and_relink_only(self):
        steps = build_wasm.recipe("x86_64-linux-gnu", 4)
        configure = steps.index(["make", "-C", "libs", "recurse", "CONF_SUBDIRS=zlib"])
        stage = ["make", "-C", "libs/zlib", "-j4", "all"]
        self.assertEqual(steps.count(stage), 1)
        probe = next(i for i, args in enumerate(steps)
                     if any("libpng" in arg and arg.startswith("CONF_SUBDIRS=") for arg in args))
        self.assertLess(configure, steps.index(stage))
        self.assertLess(steps.index(stage), probe)
        self.assertNotIn("zlib", steps[probe][-1])
        kpathsea = ["make", "-C", "texk/kpathsea", "-j4", "libkpathsea.la"]
        self.assertEqual(steps.count(kpathsea), 1)
        self.assertLess(steps.index(["make", "recurse", "CONF_SUBDIRS=texk/kpathsea"]),
                        steps.index(kpathsea))
        self.assertLess(steps.index(kpathsea), steps.index(
            ["make", "-C", "texk", "recurse", "CONF_SUBDIRS=web2c"]))
        small, large = steps[-2:]
        self.assertIn("-sINITIAL_MEMORY=67108864", " ".join(small))
        self.assertIn("-sINITIAL_MEMORY=201326592", " ".join(large))
        survey = build_wasm.survey_link(large)
        self.assertIn("-sINITIAL_MEMORY=536870912", " ".join(survey))
        self.assertEqual(" ".join(survey).replace("536870912", "201326592"), " ".join(large))
        self.assertIn("-W", large)
        self.assertEqual(small[-1], large[-1])
        for step in (small, large):
            self.assertIn("-Wl,--export-if-defined=__main_argc_argv", " ".join(step))

    def test_dangling_call_main_export_is_not_a_worker(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            directory = root / "engine/texk/web2c"
            directory.mkdir(parents=True)
            (directory / "luahbtex").write_bytes(b'var createNovaTeX; Module["callMain"] = callMain;')
            with patch.object(build_wasm.native, "run_logged"), self.assertRaisesRegex(RuntimeError, "callMain"):
                build_wasm.link_modules(root, build_wasm.recipe("x86_64-linux-gnu", 4)[-2:], {})

    def test_second_link_replaces_both_outputs_of_the_first(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            directory = root / "engine/texk/web2c"
            directory.mkdir(parents=True)

            def link(args, work, env, log):
                tag = b"large" if "-W" in args else b"small"
                (directory / "luahbtex").write_bytes(b"createNovaTeX function callMain(){} " + tag)
                (directory / "luahbtex.wasm").write_bytes(b"\0asm\x01\0\0\0" + tag)

            with patch.object(build_wasm.native, "run_logged", side_effect=link):
                assets = build_wasm.link_modules(root, build_wasm.recipe("x86_64-linux-gnu", 4)[-2:], {})
            for prefix, tag in (("engine", b"small"), ("format", b"large")):
                for suffix in (".js", ".wasm"):
                    path = root / (prefix + suffix)
                    self.assertTrue(path.read_bytes().endswith(tag))
                    self.assertEqual(assets[path.name], bench.sha(path.read_bytes()))

    def test_resource_counts_include_one_stale_item_and_a_new_worker(self):
        assets = {"engine.wasm": b"wasm", "station.tex": b"input"}
        data = dict(loads=[dict(downloaded=9, hits=0, repaired=0), dict(downloaded=0, hits=2, repaired=0),
                           dict(downloaded=5, hits=1, repaired=1)],
                    requests={"engine.wasm": 1, "station.tex": 2, "worker.js": 3})
        wasm.check_loads(data, assets)
        for index, key in enumerate(("hits", "downloaded", "repaired")):
            bad = deepcopy(data)
            bad["loads"][index][key] += 1
            with self.assertRaisesRegex(RuntimeError, "cache"):
                wasm.check_loads(bad, assets)
        for name in data["requests"]:
            bad = deepcopy(data)
            bad["requests"][name] += 1
            with self.assertRaises(RuntimeError):
                wasm.check_loads(bad, assets)

    def test_memory_growth_fake_copy_and_unreported_fallback(self):
        row = dict(memory_bytes=wasm.LIMIT, growth_refused=True, kind="edit",
                   copy_bytes=wasm.LIMIT, copy_ms=4, fallback=None)
        wasm.check_memory(row)
        for field, value in (("growth_refused", False), ("copy_bytes", 12), ("copy_ms", float("nan")),
                             ("kind", "retry")):
            with self.assertRaises(RuntimeError):
                wasm.check_memory(dict(row, **{field: value}))
        wasm.check_memory(dict(row, kind="retry", copy_bytes=0, copy_ms=None, fallback="copy-budget"))

    def test_stale_output_on_external_error(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            log = "LuaHBTeX, Version 1.24.0 (INITEX)\n" + wasm.ERROR + "\n" + wasm.CONTEXT
            self.assertEqual(wasm.inspect(root, "error", 1, log)["exit"], 1)
            with self.assertRaises(RuntimeError):
                wasm.inspect(root, "error", 1, log.replace(".tex:2:", ".tex:1:"))
            (root / "main.pdf").write_bytes(b"old")
            with self.assertRaises(RuntimeError):
                wasm.inspect(root, "error", 1, log)

    def test_different_format_sources_must_not_collide_in_memfs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            paths = []
            for name in ("first", "other"):
                folder = root / name / "texmf-dist"
                folder.mkdir(parents=True)
                source = folder / "same.tex"
                source.write_text(name)
                paths.append("INPUT " + source.as_posix())
            recorder = root / "main.fls"
            recorder.write_text("\n".join(paths))
            with self.assertRaisesRegex(RuntimeError, "Ambiguous"):
                wasm.format_resources([recorder])

    def test_changed_module_is_rejected_before_browser_launch(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            resources = {}
            for name in ("engine.js", "engine.wasm", "format.js", "format.wasm", "survey.js", "survey.wasm"):
                (root / name).write_bytes(name.encode())
                resources[name] = bench.sha(name.encode())
            header = dict(upstream=json.loads(wasm.native.PIN.read_text()),
                          builder_sha256=wasm.native.sha(Path(build_wasm.__file__)), assets=resources)
            (root / "wasm.json").write_text(json.dumps(header))
            wasm.validate_build(root)
            for name in resources:
                (root / name).write_bytes(b"other")
                with self.subTest(name=name), self.assertRaisesRegex(RuntimeError, "Changed Worker"):
                    wasm.validate_build(root)
                (root / name).write_bytes(name.encode())

    def test_survey_reloads_only_the_corrupted_font(self):
        assets = {"engine.wasm": b"wasm", "XITSMath-Regular.otf": b"font", "station.tex": b"data"}
        requests = {"worker.js": 2, "XITSMath-Regular.otf": 2, "engine.wasm": 1, "station.tex": 1}
        loads = [dict(hits=0, downloaded=12, repaired=0), dict(hits=2, downloaded=4, repaired=1)]
        wasm.check_loads(dict(loads=loads, requests=requests), assets, article=True, survey=True)
        for wrong in ({"worker.js": 1}, {"engine.wasm": 2}, {"XITSMath-Regular.otf": 1}):
            with self.assertRaisesRegex(RuntimeError, "counts|worker"):
                wasm.check_loads(dict(loads=loads, requests={**requests, **wrong}), assets,
                                 article=True, survey=True)
        loads[-1]["repaired"] = 0
        with self.assertRaisesRegex(RuntimeError, "corruption"):
            wasm.check_loads(dict(loads=loads, requests=requests), assets, article=True, survey=True)

    def test_cross_compile_only_configure_edit_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "configure").write_text("unreviewed libtool\n")
            with self.assertRaisesRegex(ValueError, "Review"):
                build_wasm.static_configure(root)

    def test_no_cancellation_or_copied_pdf_can_count_as_completion(self):
        rows = [dict(kind=k) for k in wasm.CASES]
        with patch.object(wasm, "check_loads"):
            with self.assertRaisesRegex(RuntimeError, "sequence"):
                wasm.verify_browser(None, {"rows": rows[::-1]}, {}, {})
            with patch.object(wasm, "CASES", ["cancel"]):
                for row in (dict(kind="cancel"), dict(kind="cancel", running=True, cancelled=True, pdf="old")):
                    with self.assertRaisesRegex(RuntimeError, "cancelled"):
                        wasm.verify_browser(None, {"rows": [row]}, {}, {})
