# SPDX-License-Identifier: GPL-2.0-or-later
import json
from statistics import mean, median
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

    def test_rotations_and_stop_rule_use_both_controls(self):
        for i in range(len(check.PLAN)):
            forward = check.orders(i)
            for column in zip(*forward):
                self.assertCountEqual(column, check.prior.SETTINGS)
            self.assertEqual(check.orders(i, True), [b[::-1] for b in forward])

        def build(stock, off, on):
            return [{k: [[v, "identical", [v, 1, None, 1]]]*3
                     for k, v in zip(("stock", "off", "on"), (stock, off, on))}]*3

        rows = {str(i): build(100, 101, 80) for i in range(3)}
        rows["long"] = build(1, 1, 1000)
        self.assertTrue(check.screen(rows)["extend"])
        rows.update({str(i): build(100, 120, 90) for i in range(3)})
        self.assertFalse(check.screen(rows)["extend"])  # smaller than control variation
        rows = {"a": build(100, 101, 50), "b": build(100, 100, 101), "c": build(100, 100, 101)}
        self.assertFalse(check.screen(rows)["extend"])  # improvement concentrated in a

    def test_lpeg_span_pairs_complete_builds_by_project(self):
        data = json.loads(check.DATA.read_text())
        result = check.summarize(data)
        edits = result["general"]["edit"]["pairs"]["off-on"]
        differences = []
        for p in data["projects"]:
            if p["blocks"] and p["id"] != "long":
                rows = [{a[0]: a[3][0] for a in block} for block in p["blocks"]]
                differences.append(median(r["off"]-r["on"] for r in rows))
        self.assertEqual(edits["projects"], len(differences))
        self.assertAlmostEqual(edits["ms"], mean(differences)/1e6)
        self.assertNotIn("edit", result["long"])
        self.assertNotIn("ci", result["long"]["first"]["pairs"]["off-on"])
        self.assertEqual(result["census"]["first"]["total"]["eligible"]["hits"], 11040756)

    def test_reject_missing_search_or_pass_and_changed_order(self):
        raw = check.DATA.read_text()
        for change in ("search", "default", "pass", "order", "revision", "cpu", "output", "failure"):
            data = json.loads(raw)
            p = data["projects"][0]
            block = p["blocks"][0]
            row = block[0][1]
            if change == "search":
                data["controls"]["real"][0][2] -= 1
            elif change == "default":
                data["controls"]["branch"]["default"][1] = 1
            elif change == "pass":
                row.pop()
            elif change == "order":
                block.reverse()
            elif change == "revision":
                p["revisions"].reverse()
            elif change == "cpu":
                row[2][3] = 0
            elif change == "output":
                row[1] = "other"
            else:
                next(r for r in data["projects"] if "stop" in r)["stop"][0] = "unexplained"
            with self.subTest(change=change), self.assertRaises(ValueError):
                check.validate(data)
