# SPDX-License-Identifier: GPL-2.0-or-later
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import adaptive24 as policy, verify_adaptive24


class NegativeDecisions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.folder, cache, scope = base/"doc", base/"cache", base/"search"
        for p in self.folder, cache, scope:
            p.mkdir()
        self.env = dict(TEXMFVAR=str(cache), TEXMFCACHE=str(cache), XDG_CACHE_HOME=str(cache),
                        TEXINPUTS=str(scope))
        self.font = cache/"test.luc"
        self.font.write_bytes(b"1")
        self.scope = scope
        self.exe = base/"test"
        self.exe.write_bytes(b"stub")
        self.command = [self.exe, "entry.tex"]
        self.files = {"entry.tex": b"one\ntwo\n", "part.tex": b"title"}
        (self.folder/"entry.fls").write_text("INPUT ./entry.tex\n")
        (self.folder/"entry.log").write_text("test")
        self.initial = self.key()

    def key(self):
        return policy.negative_key(self.folder, self.env, self.command, self.files, 4)

    def test_hint_only_matches_original_denial_scope(self):
        self.assertIsNotNone(self.initial)
        self.files["entry.tex"] = b"one\nthree\n"
        self.assertEqual(self.initial, self.key())
        for path in [self.scope/"shadow.sty", self.folder/"entry.aux"]:
            path.write_bytes(b"new")
            self.assertNotEqual(self.initial, self.key())
            path.unlink()
        for path in [self.exe, self.font]:
            before = self.key()
            stamp = path.stat().st_mtime_ns
            replacement = path.with_suffix(".new")
            replacement.write_bytes(path.read_bytes())
            os.utime(replacement, ns=(stamp, stamp))
            replacement.replace(path)
            self.assertNotEqual(before, self.key())
        for name in self.files:
            before = self.key()
            self.files[name] = b"new"+self.files[name]
            self.assertNotEqual(before, self.key())

    def test_missing_recorder_cannot_suppress(self):
        (self.folder/"entry.fls").unlink()
        self.assertIsNone(self.key())

    def test_removed_log_does_not_discard_the_observed_dependencies(self):
        (self.folder/"entry.log").unlink()
        def recheck():
            return policy.negative_key(self.folder, self.env, self.command, self.files, 4, self.initial[-1])
        self.assertEqual(recheck(), self.initial)
        self.exe.write_bytes(b"different")
        self.assertNotEqual(recheck(), self.initial)
        (self.folder/"entry.fls").unlink()
        self.assertIsNone(recheck())

    def test_only_one_attempt_is_suppressed_and_preflight_wins(self):
        runner = object.__new__(policy.Adaptive)
        runner.command = self.command
        runner.points, runner.proc, runner.observed = [], None, None
        runner.selection, runner.choice = 0, "try"
        args = self.folder, self.env, "entry.tex", self.files
        with patch.object(policy.dep.Efficient, "preflight", return_value=None) as gate:
            runner.hint = 4, self.initial, "clock-scan"
            self.assertEqual(runner.preflight(*args), "previous-denial")
            self.assertIsNone(runner.preflight(*args))
            runner.hint = 4, self.initial, "clock-scan"
            gate.return_value = "observation-lost"
            self.assertEqual(runner.preflight(*args), "observation-lost")
            self.assertIsNone(runner.hint)

    def test_receipt_may_not_claim_reuse_with_a_negative_decision(self):
        row = dict(choice="full", reason="previous-denial", resume=0, cause="clock-scan",
                   layout="fresh", init=[], dispatch=[], candidate=True)
        verify_adaptive24.check(row)
        for replacement in (dict(resume=1), dict(saved=[{}]), dict(cause=None), dict(layout="inherited")):
            with self.assertRaises(ValueError):
                verify_adaptive24.check(row | replacement)

    def test_local_font_stays_observed_across_full_execution(self):
        runner = object.__new__(policy.Adaptive)
        runner.hint = None
        runner.last_fonts = None
        font = self.folder/"local.otf"
        font.write_bytes(b"first")
        self.files[font.name] = font.read_bytes()
        args = self.folder, self.env, "entry.tex", self.files
        with patch.object(policy.dep.Efficient, "preflight", return_value=None):
            self.assertIsNone(runner.preflight(*args))
            font.write_bytes(b"other")
            self.files[font.name] = font.read_bytes()
            self.assertEqual("font-changed", runner.preflight(*args))
