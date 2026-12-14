# SPDX-License-Identifier: GPL-2.0-or-later
"""Negative controls for the startup probe and the single-variable experiment."""

import os
from pathlib import Path
import tempfile
import unittest

from tools import bench_experiment as exp, check_startup as startup


class StartupTests(unittest.TestCase):
    def test_readahead_requires_real_batching_and_bounded_copies(self):
        def check(fields, enabled=True):
            proc = dict(tool="engine", experiments=["NOVATEX_READAHEAD_V1 " + fields])
            exp.check_sample("readahead", dict(passes=1, processes=[proc]), enabled)

        check("100 2 1 43000 65536")
        with self.assertRaisesRegex(RuntimeError, "unsolicited"):
            check("100 2 1 43000 65536", False)
        for values in ("2 2 1 64 65536", "100 1 1 32769 65536", "100 2 2 64 65535",
                       "100 0 2 64 65536", "100 1 1 64 65536 extra"):
            with self.subTest(values=values), self.assertRaises(RuntimeError):
                check(values)

    def test_opt_in_counts_for_every_pass(self):
        record = "NOVATEX_FORMAT_V1 2 3 4"
        row = {"passes": 1, "processes": [{"tool": "engine", "experiments": [record]}]}
        exp.check_sample("format", row, True)
        with self.assertRaisesRegex(RuntimeError, "unsolicited"):
            exp.check_sample("format", row, False)
        for data in ([], [record, record], [record[:-1] + "0"], [record + " x"],
                     [record.replace(" 3", " -5")], ["OTHER 1 2 3"]):
            row["processes"][0]["experiments"] = data
            with self.subTest(data=data), self.assertRaises(RuntimeError):
                exp.check_sample("format", row, True)

    def test_probe_does_not_infer_uncached_parsing(self):
        events = "formula 1 700\nsymbols 2 140\nfont_load 3 42\notf_parse 0 0\n"
        self.assertEqual(startup.cpu_observations(events)["otf_parse"]["calls"], 0)
        for data in (events + events, events[:-2] + "1", events.replace("formula 1", "formula 0"),
                     events.replace("symbols 2", "symbols 0"), events.replace("otf_parse", "other")):
            with self.assertRaises(ValueError):
                startup.cpu_observations(data)

    def test_distinguish_font_and_unicode(self):
        glyphs = [{"font": "XITSMath-Regular", "char": char, "code": f"U+{ord(char):04X}"}
                  for char in "∇𝛁∂∮∫河"]
        glyphs[-1]["font"] = "FandolSong-Regular"
        startup.glyphs([{"glyphs": glyphs}], mixed=True)
        with self.assertRaisesRegex(RuntimeError, "Missing"):
            startup.glyphs([{"glyphs": glyphs[:-1]}], mixed=True)
        glyphs[1]["font"] = "BoldOther"
        with self.assertRaisesRegex(RuntimeError, "Changed"):
            startup.glyphs([{"glyphs": glyphs}])
        glyphs[1] = glyphs[0]
        with self.assertRaisesRegex(RuntimeError, "Missing"):
            startup.glyphs([{"glyphs": glyphs}])

    def test_paired_comparison_includes_disabled_control(self):
        row = dict(reference={"ms": 20}, off={"ms": 30}, on={"ms": 10})
        self.assertIsNone(exp.summarize([row] * 29)["reference_over_on"])
        result = exp.summarize([row] * 30)
        self.assertEqual(result["off_minus_on"]["median_delta_ms"], 20)
        self.assertEqual(result["reference_over_on"]["ci95"], [2, 2])
        self.assertEqual(result["reference_minus_off"]["median_delta_ms"], -10)

    def test_cache_audit_never_ignores_another_input_or_access_order(self):
        font = dict(name="xitsmath-regular.lua", sha256="first", source_id="xits")
        macro = dict(name="package.sty", sha256="same")
        left = dict(files=[font, macro], recorder_order=[1, 0, 1])
        changed = dict(font, sha256="second")
        right = dict(left, files=[changed, macro])
        self.assertEqual(startup.generated_difference(left, right), ("first", "second"))
        for other in (dict(right, recorder_order=[0, 1, 1]),
                      dict(right, files=[changed, dict(macro, sha256="different")]),
                      dict(right, files=[dict(changed, source_id="other"), macro]),
                      dict(right, files=[font, dict(macro, sha256="different")])):
            with self.assertRaises(RuntimeError):
                startup.generated_difference(left, other)

    def test_cache_must_be_created_before_first_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            file = root / "runtime-on/cache/subdir/xitsmath-regular.lua"
            file.parent.mkdir(parents=True)
            file.write_bytes(b"trusted fixture")
            digest = startup.native.sha(file)
            log = root / "on-empty/main.fls"
            log.parent.mkdir()
            log.write_text(f"INPUT {file}\nOUTPUT {file}\n")
            with self.assertRaises(RuntimeError):
                startup.recorded_cache(root, "on", digest)
            log.write_text(f"OUTPUT {file}\nINPUT {file}\n")
            self.assertEqual(startup.recorded_cache(root, "on", digest), file)
            file.write_bytes(b"altered")
            with self.assertRaises(RuntimeError):
                startup.recorded_cache(root, "on", digest)

    def test_cache_accepts_an_alias_of_the_job_root_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "alias").mkdir()
            root = base / "alias" / ".." / "job"
            path = root / "runtime-on/cache/xitsmath-regular.lua"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"fixture")
            digest = startup.native.sha(path)
            recorder = root / "on-empty/main.fls"
            recorder.parent.mkdir()
            recorder.write_text(f"OUTPUT {path}\nINPUT {path}\n")
            self.assertEqual(startup.recorded_cache(root, "on", digest), path)
            if os.name == "posix":
                path.parent.rename(base / "outside")
                path.parent.symlink_to(base / "outside", target_is_directory=True)
                with self.assertRaises(RuntimeError):
                    startup.recorded_cache(root, "on", digest)
