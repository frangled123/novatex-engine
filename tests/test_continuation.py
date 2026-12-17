# SPDX-License-Identifier: GPL-2.0-or-later
import os
from pathlib import Path
import sys
import tempfile
import unittest

from tools import continuation as cp, project_corpus


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.live = Path(tmp.name).resolve()
        self.files = {"doc.tex": b"first\nlast", "part/a.tex": b"part"}
        self.env = dict(FORCE_SOURCE_DATE="1", SOURCE_DATE_EPOCH="1")
        cp.prior.study.g.stage(self.live, self.files, False)
        (self.live/"doc.aux").write_bytes(b"")

    def reason(self, files):
        return cp.preflight(self.live, self.env, "doc.tex", files)

    def test_closed_tree_and_unsafe_effects(self):
        self.assertIsNone(self.reason(self.files))
        for path in ("../s", "/u", "../a.tex", "a/../b", "./x", "a\\b", "a\nb"):
            self.assertFalse(cp.private(path))
        for src in (br"\directlua{io.open('file')}", br"\openout", br"\write", br"\time",
                    br"\uniformdeviate", br"\luafunction", br"\csname", br"\file_input:n"):
            self.assertEqual(self.reason(self.files | {"part/a.tex": src}), "dynamic")
        for name in ("hidden.so", "hook.lua", "part/image.png", "font.ttf"):
            self.assertEqual(self.reason(self.files | {name: b"data"}), "open-input-set")
        (self.live/"part/new.tex").touch()
        self.assertEqual(self.reason(self.files), "unknown-output")

    def test_nested_trajectory_is_physical_and_cumulative(self):
        _, _, entry, trajectory = project_corpus.field()
        self.assertGreater(len(trajectory), 6)
        keys = []
        for (_, old), (_, new) in zip(trajectory, trajectory[1:]):
            changed, = [k for k, v in old.items() if new[k] != v]
            keys.append(changed)
        self.assertIn("chapters/records/last.tex", keys)
        self.assertIn("fig/levels.png", keys)
        self.assertIn(entry, keys)
        self.assertEqual(len(keys), len(set(keys)))

    def test_local_font_not_opened_or_recorded_can_invalidate_the_prefix(self):
        files = self.files | {"assets/font.otf": b"OTTOaa"}
        cp.prior.study.g.stage(self.live, files, False)
        (self.live/"doc.log").touch()
        (self.live/"doc.fls").write_bytes(b"INPUT ./doc.tex\n")
        job = cp.Project(self.live, None)
        job.observed = cp.Recorded(self.live, self.env, "doc", ["doc.tex"])
        self.assertIsNone(job.preflight(self.live, self.env, "doc.tex", files))
        files["assets/font.otf"] = b"OTTObb"
        cp.prior.study.g.stage(self.live, files, True)
        self.assertEqual(job.preflight(self.live, self.env, "doc.tex", files), "font-changed")
        (self.live/"assets/font.otf").unlink()
        del files["assets/font.otf"]
        self.live.joinpath("assets").rmdir()
        self.assertEqual(job.preflight(self.live, self.env, "doc.tex", files), "font-changed")

    def test_drive_relative_and_rooted_windows_paths(self):
        from pathlib import PureWindowsPath
        from unittest.mock import patch
        with patch.object(cp, "Path", PureWindowsPath):
            for name in ("/u", "/sub/main.tex", "D:sub.tex", "D:/sub.tex", "//server/share/a.tex"):
                self.assertFalse(cp.private(name))
            self.assertTrue(cp.private("sub/main.tex"))

    def test_damaged_recorder_cannot_select_a_holder(self):
        record = self.live/"doc.fls"
        (self.live/"doc.log").touch()
        cmd = ["doc.tex"]
        record.write_bytes(b"INPUT ./doc.tex\nINPUT ./part/a.tex\n")
        job = cp.Project(self.live, None)
        job.observed = cp.Recorded(self.live, self.env, "doc", cmd)
        args = self.live, self.env, "doc.tex", self.files
        self.assertIsNone(job.preflight(*args))
        old = record.stat()
        record.write_bytes(record.read_bytes().replace(b"a.tex", b"b.tex"))
        os.utime(record, ns=(old.st_atime_ns, old.st_mtime_ns))
        self.assertEqual(job.preflight(*args), "recorder-changed")
        record.unlink()
        self.assertEqual(job.preflight(*args), "recorder-lost")

    @unittest.skipUnless(sys.platform == "linux", "Linux inotify observer")
    def test_recorder_rename_missing_input_and_nested_write(self):
        def watch():
            w = cp.Watch(self.live, "doc", self.files, "doc.tex")
            self.addCleanup(w.close)
            return w

        file = self.live/"doc.fls"
        other = self.live/"part/a.tex"
        log = b"INPUT ./doc.tex\n"
        w = watch()
        temp = self.live/"recording"
        with temp.open("wb") as writer:
            writer.write(log)
            writer.flush()
            os.replace(temp, file)
            self.assertTrue(w.clean())
            other.read_bytes()
            self.assertFalse(w.clean())
            writer.write(b"INPUT ./part/a.tex\n")
            writer.flush()
            self.assertTrue(w.clean())
        self.assertFalse(w.clean())
        file.write_bytes(log)
        w = watch()
        st = other.stat()
        w.source(st.st_dev, st.st_ino)
        self.assertFalse(w.clean())
        w = watch()
        (self.live/"part/extra").write_bytes(b"effect")
        self.assertFalse(w.clean())
        w = watch()
        (self.live/"doc.tex").read_bytes()
        other.read_bytes()
        (self.live/"doc.tex").read_bytes()
        self.assertFalse(w.clean())
