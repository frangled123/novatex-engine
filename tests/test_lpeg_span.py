# SPDX-License-Identifier: GPL-2.0-or-later
import json
import unittest

from tools import check_lpeg_span as check, review_lpeg_span as probe


class SpanControls(unittest.TestCase):
    def test_scanned_bytes_include_stop_but_not_end_of_string(self):
        row = check.span([1, 9, 2, 1, 1, 1, 0, 0, 0])
        self.assertEqual((row["hits"], row["tested"]), (3, 11))
        for bad in ([1, 8, 2, 1, 1, 1, 0, 0, 0], [1, 0, 2, 1, 0, 0, 0, 0, 0]):
            with self.assertRaises(ValueError):
                check.span(bad)

    def test_samples_never_charge_a_callback_to_scanning(self):
        for line, expected in ((492, "span"), (548, "backtrack"), (564, "capture"),
                               (459, "vm"), (1409, "compile"), (1935, "capture")):
            i = probe.classify("match", f"/luapeg/lpeg.c:{line} (discriminator 1)")
            self.assertEqual(check.CPU[i], expected)
        self.assertEqual(check.CPU[probe.classify("luaV_execute", "lvm.c:?")], "luaV_execute")
        self.assertEqual(check.CPU[probe.classify("match", "other.c:492")], "other")

    def test_one_manuscript_or_tiny_share_does_not_qualify(self):
        row = dict(eligible=dict(hits=1), percent=dict(hits=2, tested=2), scan_percent=1)
        zero = dict(row, eligible=dict(hits=0), percent=dict(hits=0, tested=0))
        first = {k: row for k in range(3)}
        self.assertTrue(check.qualifies(dict(first=first, edit=first)))
        self.assertFalse(check.qualifies(dict(first=first, edit={0: row, 1: zero, 2: zero})))
        row["scan_percent"] = .49
        self.assertFalse(check.qualifies(dict(first=first, edit=first)))
