# SPDX-License-Identifier: GPL-2.0-or-later
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import novatex_v2 as host


class Delivery(unittest.TestCase):
    def test_source_collision_and_deletion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            before = {"main.tex": b"x", "inputs/old": b"1"}
            host.synchronize(root, {}, before)
            self.assertEqual(host.sources(root, "main.tex"), before)
            host.synchronize(root, before, {"main.tex": b"y"})
            self.assertFalse((root/"inputs/old").exists())
            (root/"main.pdf").write_bytes(b"private")
            with self.assertRaisesRegex(ValueError, "collides"):
                host.sources(root, "main.tex")
            with self.assertRaisesRegex(ValueError, "shadows"):
                host.synchronize(root, {}, {"main.pdf": b"new"})
            for bad in ("../project.tex", "-shell-escape.tex", "abc", "a/b.tex"):
                with self.assertRaisesRegex(ValueError, "entry"):
                    host.sources(root, bad)

    def test_incomplete_pdf_is_not_publishable(self):
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            host.checked(b"%PDF-1.5\n")

    def test_interrupted_history_never_replaces_last_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, out = Path(tmp)/"src", Path(tmp)/"pub"
            project.mkdir()
            changed = project/"main.tex"
            changed.write_bytes(b"first")
            with patch.object(host.v2_state, "Session") as owner:
                with host.Job(project, "main.tex", out, Path("engine"), {}, "") as job:
                    def fake(engine, folder, entry, env, session, deadline):
                        pdf = folder/"main.pdf"
                        pdf.write_bytes(changed.read_bytes())
                        return pdf, []
                    with patch.object(host, "build", fake), patch.object(host, "checked", return_value=1):
                        job.deliver()
                        self.assertEqual(job.target.read_bytes(), b"first")
                        changed.write_bytes(b"second")
                        with self.assertRaisesRegex(ValueError, "Stale"):
                            job.deliver(expected="first")
                        owner.return_value.close.assert_called_once()
                        self.assertEqual(job.target.read_bytes(), b"first")

    def test_no_external_program_on_collision(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, out = Path(tmp)/"src", Path(tmp)/"pub"
            project.mkdir()
            out.mkdir()
            (project/"main.tex").write_bytes(b"current")
            target = out/"main.pdf"
            target.write_bytes(b"other")
            with patch.object(host.v2_state, "Session"), patch.object(host, "invoke") as call:
                for directory in (out, project, project/"public"):
                    with self.assertRaises(ValueError):
                        host.Job(project, "main.tex", directory, Path("engine"), {}, "")
                call.assert_not_called()
                self.assertEqual(target.read_bytes(), b"other")
