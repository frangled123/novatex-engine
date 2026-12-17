# SPDX-License-Identifier: GPL-2.0-or-later
import itertools
import json
import os
from pathlib import Path
import shutil
from statistics import mean, median
import struct
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from tools import check_fmt_restore as check, review_fmt_restore as driver


def clean_controls(tmp):
    # On Windows the image can still be locked after the child exits.
    # Retry only this test's directory cleanup, never compilation or execution.
    for delay in (0.02, 0.05, 0.1, 0.2, 0.4, 0.8, 1.6):
        try:
            tmp.cleanup()
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 145):
                raise
            time.sleep(delay)
    tmp.cleanup()


class FormatReaderTests(unittest.TestCase):
    def test_fixed_leaf_spans_and_short_reads(self):
        cc = shutil.which("gcc") or shutil.which("cc")
        if cc is None:
            self.skipTest("No gcc or cc for the standalone span test")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(clean_controls, tmp)
        source = Path(__file__).with_name("fmt_control.c")
        for index, flags in enumerate(([], ["-DNO_DUMP_SHARE"], ["-DWORDS_BIGENDIAN"])):
            exe = Path(tmp.name)/(f"control-{index}" + (".exe" if os.name == "nt" else ""))
            subprocess.run([cc, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                            *flags, str(source), "-o", str(exe)], check=True, timeout=60)
            subprocess.run([str(exe)], check=True, timeout=20)

    def test_only_transient_windows_lock_can_recover(self):
        locked = PermissionError("image in use")
        locked.winerror = 5
        tmp = Mock()
        with patch.object(time, "sleep"):
            tmp.cleanup.side_effect = [locked, None]
            clean_controls(tmp)
            self.assertEqual(tmp.cleanup.call_count, 2)
            for error, count in ((PermissionError("unrelated"), 1), (locked, 8)):
                tmp.cleanup.reset_mock()
                tmp.cleanup.side_effect = error
                with self.assertRaises(PermissionError):
                    clean_controls(tmp)
                self.assertEqual(tmp.cleanup.call_count, count)

    def test_sparse_cells_keep_empty_slots_and_word_order(self):
        # One nonempty middle group, its second leaf present, then an empty tree.
        cells = [0x80000001, 0x12345678]*128
        values = [8, 12, 1, 2, 1, 0, 1, *cells, *([0]*126), *([0]*127)]
        end = len(values)*4
        data = struct.pack(f">{len(values)+3}I", *values, 7, 17, 0)
        spans = [["pair", 0, end, 2, 1, 28], ["empty", end, end+12, 0, 0, 0]]
        expected = [8, 8, 0, 12, 1, 1, 2, *values[4:], 7, 7, 0, 17, 1, 0, 0]
        self.assertEqual(driver.decode_tables(data, spans), struct.pack(f"<{len(expected)}I", *expected))
        for col, value in [(2, end-1), (3, 1), (4, 2), (5, 27)]:
            row = spans[0].copy()
            row[col] = value
            with self.subTest(field=col), self.assertRaises(ValueError):
                driver.decode_tables(data, [row])

    def test_three_way_order_is_balanced_for_each_manuscript(self):
        for i in range(11):
            self.assertCountEqual(check.orders(i), itertools.permutations(check.SETTINGS))

    def test_strict_read_write_evidence(self):
        # The last pass alone would miss a reordered operation on an earlier pass.
        row = dict(samples=[dict(order=["a", "b"]), dict(order=["b"])], raw_resources=[],
                   write_order=["log", "aux", "log"], visual="page", pages=1,
                   generated={}, warnings=[], outputs=[])
        original = check.evidence(row)
        row["samples"][0]["order"].reverse()
        self.assertNotEqual(original, check.evidence(row))
        row["samples"][0]["order"].reverse()
        row["write_order"][:2] = ["aux", "log"]
        self.assertNotEqual(original, check.evidence(row))
        with self.assertRaisesRegex(ValueError, "Ineligible"):
            check.compact(dict(passes=1, samples=[dict(trace=True)]))
        with self.assertRaisesRegex(ValueError, "Ineligible"):
            check.compact(dict(passes=2, samples=[{}], write_changes=["main.aux"]))


class FormatEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(check.DATA.read_text())

    def test_fmt_restore_separates_independent_projects_and_long_control(self):
        groups = check.validate(self.data)
        self.assertEqual(len(groups.pop("long")), 6)
        self.assertEqual(len(groups), 9)
        self.assertNotIn("xiaoshan", groups)
        for i in range(3):
            diffs = [median(r["stock"][i][0]-r["on"][i][0] for r in runs) for runs in groups.values()]
            result = check.stats.comparison(groups, "stock", "on", i)
            self.assertEqual(result["pairs"], 54)
            self.assertAlmostEqual(result["ms"], mean(diffs)/1e6)
            projects = [check.paired(runs, "stock", "on", i) for runs in groups.values()]
            self.assertEqual(min(p["worst_ms"] for p in projects), result["worst"][0])
            self.assertEqual(mean(p["delta_rss_kib"] for p in projects), result["delta_rss_kib"])

    def test_diagnostic_and_whole_process_fail_closed(self):
        for field in ("block", "order", "sample", "delivery", "phase", "skip", "failure", "revision",
                      "count", "fallback", "span", "probe", "state", "extra", "recipe", "wrong-engine"):
            data = json.loads(check.DATA.read_text())
            group = data["projects"][0]
            block = group["blocks"][0]
            audit = data["audit"]
            if field == "block":
                group["blocks"].pop()
            elif field == "order":
                block.reverse()
            elif field == "sample":
                block[0][1].pop()
            elif field == "delivery":
                block[0][1][1] = "other"
            elif field == "phase":
                block[0].pop()
            elif field == "skip":
                data["projects"].pop(3)
            elif field == "failure":
                audit["failures"]["second-on"] = 0
            elif field == "revision":
                group["revisions"].reverse()
            elif field == "count":
                audit["controls"]["on"]["counts"][1] += 1
            elif field == "fallback":
                audit["controls"]["unknown"]["reasons"].clear()
            elif field == "span":
                audit["trees"][0][2] = 0
            elif field == "probe":
                data["clock"][1][1] = 0
            elif field == "state":
                audit["state"] = "z"*64
            elif field == "extra":
                data["build"]["inputs"]["path"] = "private"
            elif field == "recipe":
                data["build"]["inputs"]["builder"] = "0"*64
            else:
                data["build"]["binaries"]["candidate"] = data["build"]["inputs"]["reference"]
            with self.subTest(field=field), self.assertRaises(ValueError):
                check.validate(data)
