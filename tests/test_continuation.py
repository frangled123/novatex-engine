# SPDX-License-Identifier: GPL-2.0-or-later
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import continuation as cp, project_corpus, verify_checkpoint, verify_runs


class ProjectTests(unittest.TestCase):
    def test_run_audit_accounts_for_builds_and_multiple_words(self):
        a = b"NVSPAN 70 20 13 29 100 6 3\n"
        b = b"NVRUN 4 4 2 1 48 15 1 0"
        parsed = verify_runs.decode(a+b)
        self.assertEqual((parsed["old_reads"], parsed["crossings"]), (59, 8))
        for report in (a, a+b+b"\n"+b, a+b.replace(b"48", b"0"), a+b.replace(b"4 4", b"3 4"),
                       a+b.replace(b"15", b"29"), a+b.replace(b"2 1", b"3 1")):
            with self.assertRaises(ValueError):
                verify_runs.decode(report)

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

    def test_initial_state_is_retired_on_cache_or_source_replacement(self):
        self.live.joinpath("doc.aux").unlink()
        cache = self.live/"fonts"
        cache.mkdir()
        env = dict.fromkeys(("TEXMFVAR", "TEXMFCACHE", "XDG_CACHE_HOME"), str(cache))
        self.assertIsNone(cp.cache_stamp(env))
        resource = cache/"data"
        resource.write_bytes(b"initial")
        root = self.live/"workspace"
        root.mkdir()
        args = root, ["engine", "doc.tex"], env
        with patch.object(cp.prior.Ledger, "select", return_value=0), \
                patch.object(cp.prior.Ledger, "step", return_value=1):
            for change in ("source", "cache", "workspace", "environment"):
                ledger = cp.ConvergenceLedger.__new__(cp.ConvergenceLedger)
                self.assertEqual(ledger.select(*args, self.files), 0)
                self.assertEqual(ledger.seed(6), 1)
                aux = root/"doc.aux"
                aux.write_bytes(b"new")
                self.assertEqual(ledger.select(*args, self.files), 1)
                current, files = list(args), self.files.copy()
                if change == "source":
                    files["part/a.tex"] = b"edit"
                elif change == "cache":
                    old = resource.stat()
                    resource.write_bytes(b"changed!")
                    os.utime(resource, ns=(old.st_atime_ns, old.st_mtime_ns))
                elif change == "workspace":
                    current[0] = self.live
                else:
                    current[2] = env | {"ROLE": "different"}
                self.assertEqual(ledger.select(*current, files), 0)
                self.assertEqual(ledger.select(*args, self.files), 0)
                aux.unlink()

    def test_initialization_is_not_a_page_hit(self):
        sample = dict(execution=[28, 0, 0, 60, 4, 1], resume=1, changed_byte=None,
                      boundary=dict(initial=True, lines=0, pages=0, pos=2))
        verify_checkpoint.check_execution(sample)
        for bad in (dict(resume=2), dict(changed_byte=0), dict(execution=[28, 0, 1, 60, 4, 1])):
            with self.assertRaises(ValueError):
                verify_checkpoint.check_execution(sample | bad)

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
