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
    def archive(self):
        return json.loads((Path(__file__).resolve().parents[1]/"benchmarks/general/guards.json").read_text())

    def test_session_reaping_is_inclusive(self):
        data = self.archive()
        expected = guard_results.validate(data)
        for policy in ("strict", "final"):
            for name in ("ABZL", "ABZLD"):
                sessions = [b["session"][name] for g in data[policy]["cases"] for b in g["blocks"]]
                self.assertTrue(any(reap > end for _, end, reap in sessions))
                for session in sessions:
                    session[2] = 0
                actual = guard_results.validate(data)[policy][name]
                self.assertEqual(actual["session_ms"], expected[policy][name]["session_ms"])
                self.assertEqual(actual["reap_ms"], [0, 0])

    def test_reject_invalid_session_and_memory(self):
        for policy, name in (("final", "ABZLD"), ("strict", "ABZL")):
            for index, value in ((0, -1), (1, -10_000_000_000), (2, -1), (0, True), (1, 1.5), (2, 10**15)):
                with self.subTest(policy=policy, index=index, value=value):
                    data = self.archive()
                    for group in data[policy]["cases"]:
                        for block in group["blocks"]:
                            block["session"][name][index] = value
                    with self.assertRaises(ValueError):
                        guard_results.validate(data)
            for key, value in (("Rss", -1), ("Pss", True), ("Pss", 10**12), ("Private_Dirty", 10**12)):
                with self.subTest(policy=policy, key=key):
                    data = self.archive()
                    arms = data[policy]["cases"][0]["blocks"][0]["rows"][0]["arms"]
                    next(arm for arm in arms if arm["arm"] == name)["idle"][key] = value
                    with self.assertRaises(ValueError):
                        guard_results.validate(data)

    def test_pass_and_observer_budgets(self):
        for field in ("rss", "ns", "publish_ns", "pass", "bind_ns", "reap_ns", "events_ns", "hash_ns",
                      "directory_ns", "retained_bytes", "physical_files"):
            with self.subTest(field=field):
                data = self.archive()
                arms = data["final"]["cases"][0]["blocks"][0]["rows"][0]["arms"]
                item = next(arm for arm in arms if arm["arm"] == "ABZLD")
                if field == "pass":
                    item["passes_detail"][0][0] += .25
                elif field in item:
                    item[field] = float(item[field])
                else:
                    elapsed, counts, *_ = item["guard"][0]
                    counts[field] = -1 if field == "physical_files" else elapsed + guard.LIMIT
                with self.assertRaises(ValueError):
                    guard_results.validate(data)

    def test_each_observer_policy_keeps_its_own_rejections(self):
        data = self.archive()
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
