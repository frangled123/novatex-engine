# SPDX-License-Identifier: GPL-2.0-or-later
"""Fail closed when a waiting preamble can no longer represent this request."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import portable_session as live, windows_twins


class SingleUse(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "project"
        self.initial = live.project()
        self.files = live.project("first")
        live.replay.stage(self.folder, {k: v for k, v in self.initial.items() if k != "body.tex"})
        self.runtime = self.root / "fixture.cls"
        self.runtime.write_bytes(b"initial")
        self.deps = {self.runtime: live.native.sha(self.runtime)}

    def check(self, files=None):
        return live.invalidation(self.initial, files or self.files, live.bench.ENV, self.folder, self.deps)

    def test_only_a_known_body_edit_may_resume(self):
        self.assertIsNone(self.check())
        self.assertEqual(self.check(live.project("dependency")), "dependency-changed")
        self.assertEqual(self.check({**self.files, "unexpected.tex": b""}), "project-changed")
        self.assertEqual(self.check({**self.files, "body.tex": b"other"}), "unreviewed-body")
        self.assertEqual(live.invalidation(self.initial, self.files, {}, self.folder, self.deps),
                         "environment-changed")

    def test_runtime_and_staged_file_content(self):
        self.runtime.write_bytes(b"changed")
        self.assertEqual(self.check(), "runtime-changed")
        (self.folder / "main.tex").write_bytes(b"changed")
        self.assertEqual(self.check(), "staged-input-changed")
        (self.folder / "body.tex").touch()
        self.assertEqual(self.check(), "unexpected-file")

    def test_unsupported_observer_does_not_enter_procfs(self):
        with patch.object(live.sys, "platform", "other"), self.assertRaisesRegex(ValueError, "Unsupported"):
            live.observe(None, (), "other")

    def test_required_windows_toolchains_cannot_be_skipped(self):
        for target in (windows_twins.UCRT, windows_twins.ARM):
            with self.subTest(arch=target.arch), self.assertRaisesRegex(RuntimeError, "UNSUPPORTED required"):
                windows_twins.require_toolchain(self.root, target)
        with patch.object(windows_twins, "MSYS", self.root), patch.object(windows_twins.sys, "platform", "win32"), \
                patch.object(windows_twins.check_platform, "architectures", return_value={"host": "x64"}), \
                patch.object(windows_twins.bench, "executable"), patch.object(windows_twins.native, "verify"), \
                self.assertRaisesRegex(SystemExit, "UNSUPPORTED required native x64"):
            windows_twins.main()
