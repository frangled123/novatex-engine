# SPDX-License-Identifier: GPL-2.0-or-later
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import bench, novatex_state as state, novatex_cli as cli, check_stable


class StableInputs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.entry = self.root / "测量 1.tex"

    def admit(self, files):
        check_stable.stage(self.root, files, self.entry.name)
        return state.admitted(self.root, self.entry, cli.snapshot(self.root, self.entry.stem))

    def test_connected_literal_order_is_part_of_the_key(self):
        x, y = self.admit(check_stable.project(20)), self.admit(check_stable.project(21, "cba"))
        self.assertNotEqual(x, y)
        self.assertEqual(x[1:], y[:0:-1])
        files = check_stable.project(12)
        for bad in (br"\input{../outside.tex}", br"\input{notes/a.tex}", br"\input{none.tex}"):
            self.assertIsNone(self.admit({**files, "notes/a.tex": bad}))

    def test_dynamic_hidden_tokens_and_side_effects_are_not_admitted(self):
        files = check_stable.project(14)
        for bad in (br"\directlua{}", br"\xdef\msg{hello}", br"\write18{}", br"\csname input\endcsname",
                    br"\today", br"\time", br"\uniformdeviate", b"^^5c", br"\includegraphics{image.png}"):
            with self.subTest(bad=bad):
                self.assertIsNone(self.admit({**files, "notes/b.tex": bad}))

    def test_unobserved_files_and_shadows(self):
        files = check_stable.project(3)
        for name in ("extra.tex", "article.cls", "notes/tile.png", "x.otf", "index.lua"):
            self.assertIsNone(self.admit({**files, name: b"no"}))
            (self.root / name).unlink()

    def test_private_inventory_binds_bytes_and_names(self):
        (self.root / "x.aux").write_bytes(b"previous")
        proof = state.local_files(self.root)
        (self.root / "x.aux").write_bytes(b"modified")
        self.assertNotEqual(proof, state.local_files(self.root))
        (self.root / "x.aux").write_bytes(b"previous")
        (self.root / "shadow.sty").touch()
        self.assertNotEqual(proof, state.local_files(self.root))

    def test_tool_and_lookup_changes_override_matching_revision(self):
        files = check_stable.project(7)
        order = self.admit(files)
        hashes = cli.snapshot(self.root, self.entry.stem)
        with tempfile.TemporaryDirectory() as tmp, patch.object(state.sys, "argv", [__file__]):
            side = Path(tmp)
            target = side / "preview.pdf"
            target.write_bytes(b"last")
            for runtime, reason in [("new", "tools-changed"), ("same", "lookup-or-resource-changed")]:
                note = {}
                session = state.Session(side)
                session.saved = dict(runtime="same", env=bench.ENV.copy(), order=order, folder=self.root,
                                     private=state.local_files(self.root), result=dict(sha256=state.sha(target)),
                                     resources=b"old", files=hashes, cold_ms=10)
                with patch.object(session, "evidence", return_value=b"new"):
                    _, _, saved = session.select(bench, self.root, self.entry, hashes, target, runtime, note)
                self.assertIsNone(saved)
                self.assertEqual(note["reason"], reason)
                session.drop()
