# SPDX-License-Identifier: GPL-2.0-or-later
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import bench, novatex_cli as cli, novatex_state as state, trace_preview


class Overlap(unittest.TestCase):
    def test_independent_probe_contents_and_count(self):
        response = subprocess.CompletedProcess([], 0, b"tool version\n")
        with patch.dict(bench.ENV), patch.object(bench, "executable", return_value=__file__), \
                patch.object(subprocess, "run", return_value=response) as run:
            expected = cli.check_runtime(bench)
            self.assertEqual(cli.check_runtime(bench, True), expected)
            self.assertEqual(run.call_count, 8)
            run.side_effect = subprocess.TimeoutExpired("probe", 15)
            with self.assertRaises(subprocess.TimeoutExpired):
                cli.check_runtime(bench, True)

    def test_no_overlap_in_audit_or_default(self):
        for switches in ([], ["--full"], ["--preview", "--audit"], ["--candidate", "x"]):
            with patch.object(sys, "argv", ["dev", "--overlap-checks", *switches]), \
                    redirect_stderr(StringIO()) as error, self.assertRaises(SystemExit):
                cli.main()
            self.assertIn("--overlap-checks requires", error.getvalue())

    def test_changed_private_state_stops_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            entry = folder / "main.tex"
            entry.write_bytes(b"a")
            pdf = folder / "main.pdf"
            pdf.touch()
            with patch.object(sys, "argv", [__file__]):
                session = state.Session(folder)
            with patch.object(session, "evidence", return_value=b"proof"):
                observation = session.prepare(bench, folder, entry, {})
            session.validate(folder, pdf, observation)
            entry.write_bytes(b"b")
            with self.assertRaisesRegex(RuntimeError, "Private state changed"):
                session.validate(folder, pdf, observation)

    def test_reason_does_not_contain_recorder_names(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(sys, "argv", [__file__]):
            folder = Path(tmp)
            session = state.Session(folder)
            (folder / "main.fls").write_bytes(b"INPUT hidden.opaque\n")
            self.assertIsNone(session.evidence(bench, folder, folder / "main.tex", {}))
            self.assertEqual(session.issue, "recorder-relative-missing-other")

    def test_nested_exclusive_clock_and_idle(self):
        with patch.object(trace_preview.time, "perf_counter_ns", side_effect=[0, 2, 4, 7, 11, 14, 70, 75]):
            clock = trace_preview.Phases()
            with clock.charge("stage"):
                with clock.charge("typeset"):
                    pass
            self.assertEqual(clock.report()["ns"], {"startup": 5, "stage": 6, "typeset": 3})
            clock.change("protocol")
            self.assertEqual(clock.report()["ns"], {"protocol": 5})
