# SPDX-License-Identifier: GPL-2.0-or-later
from argparse import Namespace
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import develop as dev


class Development(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        self.root, self.output = folder/"project", folder/"out"
        self.root.mkdir()
        self.entry = self.root/"main.tex"
        self.entry.write_bytes(b"before")
        self.args = Namespace(entry=self.entry, output=self.output, profile=folder/"profile",
                              cancel_file=None, timeout=120, session=True)
        self.preview = dev.Preview(self.args, self.root, self.output)
        self.addCleanup(self.preview.drop)

    @unittest.skipUnless(all(shutil.which(k) for k in ("lualatex", "pdfinfo", "pdftoppm", "pdftotext")),
                         "Local LuaLaTeX and Poppler required")
    def test_installed_complete_fallback_on_this_platform(self):
        self.entry.write_bytes(br"\documentclass{article}\begin{document}A small test.\end{document}")
        result = subprocess.run([sys.executable, dev.__file__, self.entry, "--output", self.output,
                                 "--profile", self.args.profile], check=True, capture_output=True, timeout=250)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt["mode"], "full-fallback")
        self.assertTrue(receipt["verified"] and receipt["reason"])
        self.assertEqual({r["stage"] for r in receipt["calls"]}, {"clean", "full"})
        self.assertEqual(receipt["sha256"], dev.cli.digest(self.output/"main.pdf"))
        if not dev.supported():
            self.assertIn("unavailable on this host", receipt["reason"])
        print("Verified development CLI full fallback", sys.platform, receipt["pages"], "page(s)")

    def test_unavailable_platform_drops_session_before_full(self):
        for platform in ("darwin", "win32"):
            with patch.object(dev.sys, "platform", platform), redirect_stderr(StringIO()), \
                    patch.object(dev.cli, "check_runtime", return_value={}), \
                    patch.object(dev.cli, "compile_entry", return_value={"verified": True}) as build:
                self.preview.names = {"stale"}
                row = self.preview.build()
                self.assertIsNone(self.preview.names)
                self.assertTrue(row["verified"])
                self.assertEqual(row["mode"], "full-fallback")
                self.assertIn("unavailable", row["reason"])
                self.assertEqual(build.call_count, 1)

    def test_profile_resolution_failure_reaches_verified_fallback(self):
        resolve = Path.resolve

        def restricted(path, *args, **kwargs):
            if path == self.args.profile:
                raise PermissionError("profile inaccessible")
            return resolve(path, *args, **kwargs)

        argv = ["develop.py", str(self.entry), "--output", str(self.output), "--profile", str(self.args.profile)]
        with patch.object(dev.sys, "argv", argv), patch.object(Path, "resolve", restricted), \
                patch.object(dev, "supported", return_value=True), redirect_stdout(StringIO()) as out, \
                redirect_stderr(StringIO()), patch.object(dev.cli, "check_runtime", return_value={}), \
                patch.object(dev.cli, "compile_entry", return_value={"verified": True}) as full:
            self.assertEqual(dev.main(), 0)
        row = json.loads(out.getvalue())
        self.assertEqual(row["mode"], "full-fallback")
        self.assertIn("profile inaccessible", row["reason"])
        self.assertEqual(full.call_args.kwargs["expected_sources"], dev.inputs(self.root, self.entry))
        self.assertFalse((self.output/".busy").exists())

    def test_source_drift_never_retargets_a_rejected_request(self):
        def drift(*args):
            self.entry.write_bytes(b"after")
            raise ValueError("lost profile")
        with patch.object(self.preview, "native", side_effect=drift), redirect_stderr(StringIO()), \
                patch.object(dev.cli, "compile_entry") as fallback:
            with self.assertRaisesRegex(RuntimeError, "revision changed"):
                self.preview.build()
            fallback.assert_not_called()

    def test_edit_during_runtime_probe_cannot_retarget_fallback(self):
        def probe(bench):
            self.entry.write_bytes(b"edit during setup")
            return {}

        with patch.object(dev, "supported", return_value=False), redirect_stderr(StringIO()), \
                patch.object(dev.cli, "check_runtime", side_effect=probe), \
                patch.object(dev.bench, "executable", return_value="lualatex"), \
                patch.object(dev.cli, "build") as build:
            with self.assertRaisesRegex(RuntimeError, "revision changed during setup"):
                self.preview.build()
            build.assert_not_called()

    def test_cancel_during_native_attempt_cannot_publish_fallback(self):
        self.args.cancel_file = self.root.parent/"cancel"

        def cancelled(*args):
            self.args.cancel_file.touch()
            raise ValueError("profile lost")

        with patch.object(self.preview, "native", side_effect=cancelled), redirect_stderr(StringIO()), \
                patch.object(dev.cli, "check_runtime", return_value={}), patch.object(dev.cli, "compile_entry") as full:
            with self.assertRaisesRegex(RuntimeError, "cancelled"):
                self.preview.build()
            full.assert_not_called()

    def test_failed_full_probe_restores_clock_for_next_request(self):
        def ambient(bench):
            bench.ENV.clear()
            bench.ENV.update(TZ="different")
            return {}
        with patch.object(dev, "supported", return_value=False), redirect_stderr(StringIO()), \
                patch.object(dev.cli, "check_runtime", side_effect=ambient), \
                patch.object(dev.cli, "compile_entry", side_effect=RuntimeError("broken document")):
            before = dev.bench.ENV.copy()
            with self.assertRaisesRegex(RuntimeError, "broken document"):
                self.preview.build()
            self.assertEqual(before, dev.bench.ENV)

    def test_protocol_never_reuses_a_pdf_and_serializes_writers(self):
        with dev.cli.destination(self.args):
            with self.assertRaises((FileExistsError, RuntimeError)):
                with dev.cli.destination(self.args):
                    self.fail("two writers")
        with redirect_stdout(StringIO()) as out, \
                patch.object(dev.Preview, "build", return_value=dict(verified=True)) as build:
            self.assertEqual(dev.serve(self.args, ["1", "1", "true", "0", "broken", "2"]), 0)
        self.assertEqual(build.call_count, 2)
        rows = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([r["verified"] for r in rows], [True, False, False, False, False, True])
        self.assertFalse((self.output/".busy").exists())

    def test_pass_discloses_retirement_and_stock(self):
        sample = dict(ns=1000, guard=50, candidate=False, resume=0, reason="unsupported")
        self.assertEqual(dev.dispatch(sample)["path"], "stock")
        sample.update(candidate=True, resume=1, boundary={"initial": False}, reason=None, retired="clock")
        self.assertEqual(dev.dispatch(sample)["path"], "body")
        self.assertEqual(dev.dispatch(sample)["reason"], "clock")
