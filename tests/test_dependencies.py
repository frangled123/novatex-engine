# SPDX-License-Identifier: GPL-2.0-or-later
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import dependencies as guard, guard_results, review_general


class ScoringTests(unittest.TestCase):
    def test_each_observer_policy_keeps_its_own_rejections(self):
        root = Path(__file__).resolve().parents[1]/"benchmarks/general"
        data = json.loads((root/"guards.json").read_text())
        both = guard_results.validate(data)
        self.assertEqual(sum(both["strict"]["ABZLD"]["edits"].values()), 30)
        self.assertGreater(both["final"]["ABZLD"]["idle_probes"], 0)
        for block in data["final"]["cases"][0]["blocks"]:
            block["rows"][0]["receipt"][1] = "a"*64
        with self.assertRaises(ValueError):
            guard_results.validate(data)

    def test_equal_pdf_does_not_supply_the_auxiliary_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"test.pdf"
            p.write_bytes(b"one")
            fields = dict(pdf_sha256=hashlib.sha256(b"one").hexdigest(), pages=[], glyphs=[])
            ref = (dict(fields, generated="old", warnings=[], aux={}), b"one", None, ({}, 1))
            row = dict(aux={}, warnings=[], generated="new", outputs={}, passes=1)
            with patch.object(review_general.bp.daily, "check_pdf", return_value=fields) as check:
                review_general.inspect(p, row, ref, "ordinary", exact=True)
                self.assertIn("generated", row["differences"])
                check.assert_not_called()
                p.write_bytes(b"two")
                review_general.inspect(p, row, ref, "ordinary", exact=True)
                check.assert_called_once_with(p)
                self.assertIn("unexplained bytes", row["differences"])
                p.write_bytes(b"one")
                ref[0]["pdf_sha256"] = "f"*64
                with self.assertRaisesRegex(RuntimeError, "Unbound PDF reference"):
                    review_general.inspect(p, row, ref, "ordinary", exact=True)


@unittest.skipUnless(sys.platform == "linux" and Path("/proc/self/fdinfo").exists(),
                     "Linux inotify and procfs")
class DependencyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.cache = self.base/"cache"
        self.cache.mkdir()
        self.file = self.cache/"font.luc"
        self.file.write_bytes(b"same")
        self.exe = Path("/proc/self/exe").resolve()

    def arm(self):
        m = guard.Monitor()
        self.addCleanup(m.close)
        m.directory(self.cache, names=True)
        m.phase(guard.metrics())
        m.check([self.file, self.exe], self.exe, os.getpid())
        return m

    def test_reuse_checks_mapped_bytes_even_without_notifications(self):
        m = self.arm()
        m.phase(guard.metrics())
        m.check([self.file, self.exe], self.exe, os.getpid())
        self.assertEqual(m.stats["compared_bytes"], 4)
        self.assertEqual(m.stats["reused_bytes"], self.exe.stat().st_size)
        # Force the worst case: a previous writable mapping changes bytes
        # but no new event and no metadata delta are available.
        key = m.known[self.file]
        m.verified.clear()
        self.file.write_bytes(b"lost")
        with patch.object(guard, "stamp", return_value=key), self.assertRaisesRegex(ValueError, "writable"):
            m.content(self.file, key)
        m.close()
        self.assertFalse(m.data)
        with self.assertRaises(ValueError):
            m.drain()

    def test_new_then_removed_name_and_directory_replacement(self):
        m = self.arm()
        probe = self.cache/"probe"
        probe.write_bytes(b"x")
        probe.unlink()
        with self.assertRaises(ValueError):
            m.drain()
        m = self.arm()
        moved = self.base/"old"
        self.cache.rename(moved)
        self.cache.mkdir()
        os.rename(moved/"font.luc", self.file)
        with self.assertRaises(ValueError):
            m.phase(guard.metrics())

    def test_cache_probe_during_boot_and_idle_but_never_during_replay(self):
        m = self.arm()
        leaf = self.cache/"probe"
        leaf.touch()
        leaf.unlink()
        m.drain(bootstrap=True)
        self.assertEqual(m.stats["probes"], 1)
        leaf.write_bytes(b"temporary")
        leaf.unlink()
        m.drain(idle=True)
        self.assertEqual(m.stats["idle_probes"], 1)
        leaf.touch()
        with self.assertRaises(ValueError):
            m.drain(bootstrap=True)

    def test_permission_rename_delete_and_equal_timestamp_replacement(self):
        for action in ("mode", "move", "replace", "content", "delete"):
            with self.subTest(action=action):
                self.file.write_bytes(b"same")
                self.file.chmod(0o600)
                before = self.file.stat()
                m = self.arm()
                if action == "mode":
                    self.file.chmod(0o400)
                    self.file.chmod(0o600)
                elif action == "move":
                    self.file.rename(self.cache/"renamed")
                elif action == "delete":
                    self.file.unlink()
                else:
                    temp = self.cache/"new" if action == "replace" else self.file
                    temp.write_bytes(b"lost")
                    os.utime(temp, ns=(before.st_atime_ns, before.st_mtime_ns))
                    if temp != self.file:
                        temp.replace(self.file)
                with self.assertRaises(ValueError):
                    m.phase(guard.metrics())
                m.close()

    def test_overflow_unknown_or_recycled_mapping_and_short_events(self):
        for event in (struct.pack("iIII", -1, 0x4000, 0, 0),
                      struct.pack("iIII", 1, 0x8000, 0, 0),
                      struct.pack("iIII", 999, 2, 0, 0), b"\x11"):
            m = self.arm()
            with patch.object(guard.os, "read", side_effect=[event, BlockingIOError()]):
                with self.assertRaises(ValueError):
                    m.drain()
            with self.assertRaises(ValueError):
                m.drain()
        m = self.arm()
        wd = next(iter(m.watches))
        m.watches[wd] = ((0, 0), False)
        with self.assertRaises(ValueError):
            m.phase(guard.metrics())

    def test_index_update_and_nested_input_directory(self):
        roots = [self.base/str(i) for i in range(3)]
        project = self.base/"work"
        child = project/"one"/"two"
        child.mkdir(parents=True)
        for root in roots:
            root.mkdir()
            (root/"ls-R").write_bytes(b"index")
        env = dict(TEXMFHOME="{"+",".join(map(str, roots))+"}", TEXMFVAR=str(self.cache))
        for action in ("index", "nested"):
            m = guard.Monitor()
            self.addCleanup(m.close)
            m.bind(project, ["one/two/doc.tex"], env)
            if action == "index":
                (roots[0]/"ls-R").write_bytes(b"other")
            else:
                child.rename(project/"moved")
            with self.assertRaises(ValueError):
                m.phase(guard.metrics())
