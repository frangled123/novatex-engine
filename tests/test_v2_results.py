# SPDX-License-Identifier: GPL-2.0-or-later
from collections import Counter
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import v2_analysis, v2_benchmark, v2_controls, v2_fixture, v2_results as r


class PairedDeliveries(unittest.TestCase):
    @staticmethod
    def fixture():
        path = Path(__file__).resolve().parents[1]/"benchmarks/general/v2.json"
        return v2_fixture.expand(json.loads(path.read_text(encoding="utf-8")))

    def test_frozen_delivery_set_includes_failures_and_complete_pairs(self):
        data = self.fixture()
        with patch.object(r.prior, "interval", return_value=(0, 0)):
            result = v2_analysis.analyze(data)
        self.assertEqual(result["outcomes"]["xiaoshan"], "overfull-vbox-line-13")
        self.assertEqual([result["counters"][k] for k in
                          ("all", "ok", "overfull-vbox-line-13", "failed", "difference")],
                         [906, 891, 10, 1, 4])
        edit = result["summaries"]["edit"]
        self.assertEqual(edit["snap"]["n"], 10)
        self.assertEqual((edit["ABCD"]["pairs"], edit["ABCD"]["slower"]), (28, 8))
        self.assertAlmostEqual(edit["ABCD"]["speed"][1], .9371)
        self.assertEqual(result["observations"]["edit"]["d"], 85657)
        self.assertEqual(data["groups"][14]["id"], "long")
        self.assertEqual(edit["ABCD"]["projects"]["long"][:2], [780.362, 1004.2956])

    def test_changed_revision_order_or_read_sequence_never_qualifies(self):
        for key, value, error in (("revision", "different", "revision"), ("arm", "stock", "order"),
                                  ("evidence", "different", "per-pass")):
            data = self.fixture()
            rows = data["groups"][0]["rows"]
            row = next(x for x in rows if x["phase"] == "edit" and
                       x["arm"] == "ABCD" and x["block"] == 0)
            row[key] = value
            with self.assertRaisesRegex(ValueError, error):
                v2_analysis.analyze(data)
        data = self.fixture()
        data["groups"][0]["rows"].pop()
        with self.assertRaisesRegex(ValueError, "fresh edit"):
            v2_analysis.analyze(data)

    def test_empty_cache_and_bibliography_must_use_verified_controls(self):
        data = self.fixture()
        controls = data["controls"]
        args = (controls, data["ordinary"])
        with patch.object(r.prior, "interval", return_value=(0, 0)):
            summary = v2_analysis.controls(*args)
        self.assertEqual(summary["cold"]["n"], 4)
        self.assertEqual(set(summary["bibtex_ms"]), set(r.NATIVE))
        commands = controls["bibtex"][1]["rows"][0]["commands"]
        commands.remove("bibtex")
        with self.assertRaisesRegex(ValueError, "bibliography"):
            v2_analysis.controls(*args)
        controls["cold"][0]["rows"][0]["proof"] = "changed"
        with self.assertRaisesRegex(ValueError, "cold evidence"):
            v2_analysis.controls(*args)

    def test_resume_cannot_replace_a_measurement_or_use_a_different_tree(self):
        shared = dict.fromkeys(("ordinary", "audit", "schedule", "platform", "executables", "trees"))
        failed = dict(index=0, id="a", finished=False, rows=[])
        complete = dict(failed, finished=True, rows=[{"ns": 50}])
        old = dict(shared, groups=[failed], finished=False)
        new = dict(shared, groups=[complete], finished=True)
        self.assertEqual(v2_fixture.combine([old, new]), new)
        for a, b in ((new, new), (old, dict(new, trees="other")),
                     (dict(old, groups=[dict(failed, rows=[{"ns": 17}])]), new)):
            with self.assertRaises(ValueError):
                v2_fixture.combine([a, b])

    def test_only_the_generated_clock_field_can_vary(self):
        payload = (b"\x1bLuaS\x01font-data\x04\x05meta\x04\x08created\x04\x14"
                   b"2026-01-10 10:10:09\x04\x08formats\x04\x09modified\x04\x0bstatistics\x00")
        parse = v2_controls.generated_stamp
        a, b = parse(payload), parse(payload.replace(b":09", b":12"))
        self.assertNotEqual(a["payload"], b["payload"])
        self.assertEqual(a["stable"], b["stable"])
        self.assertNotEqual(a["stable"], parse(payload.replace(b"font", b"foNt"))["stable"])
        self.assertIsNone(parse(payload*2))
        self.assertIsNone(parse(payload[1:]))
        with self.assertRaises(ValueError):
            parse(payload.replace(b":09", b":74"))

    def test_rejected_reference_retires_its_entire_project(self):
        def failure(setup, trees, folder, project, files, row):
            self.assertFalse(list(folder.iterdir()))
            (folder/"rejected.aux").write_bytes(b"stale")
            raise RuntimeError("Overfull \\vbox at line 13")
        with tempfile.TemporaryDirectory() as tmp, patch.object(v2_benchmark.study, "trial", failure):
            for name in ("rejected.tex", "next.tex"):
                record = {}
                self.assertFalse(v2_benchmark.clean_references({}, None, name, [{}], Path(tmp), record))
                self.assertEqual(record["reference_failure"], "overfull-vbox-line-13")
                self.assertFalse(list(Path(tmp).iterdir()))

    def test_no_snapshot_credit_on_an_unverified_pass_or_phase(self):
        row = dict(arm="snap", phase="edit", passes=1)
        check = dict(row, block="observe", outcome="ok")
        self.assertTrue(v2_analysis.eligible({"rows": [check]}, row))
        for bad in (dict(phase="first"), dict(passes=2), dict(outcome="difference"),
                    dict(block=1), dict(arm="plain")):
            self.assertFalse(v2_analysis.eligible({"rows": [check | bad]}, row))

    def test_never_report_incomplete_groups_or_swapped_builds(self):
        data = dict(ordinary={"audit": False, "inputs": 0}, audit={"audit": True, "inputs": 0},
                    groups=[dict(id="case", finished=False)], finished=False)
        with self.assertRaisesRegex(ValueError, "Missing"):
            v2_analysis.analyze(data)
        self.assertEqual(v2_analysis.analyze(data, partial=True)["outcomes"], {})
        data["ordinary"]["audit"] = True
        with self.assertRaisesRegex(ValueError, "probes"):
            v2_analysis.analyze(data, partial=True)

    def test_positions_neighbours_and_reversed_orders(self):
        for index in range(3):
            matrix = [r.schedule(i, 0)[index] for i in range(len(r.ARMS))]
            for i, order in enumerate(matrix):
                self.assertEqual(set(order), set(r.ARMS))
                self.assertEqual(order[::-1], r.schedule(i, 1)[index])
            for column in zip(*matrix):
                self.assertEqual(set(column), set(r.ARMS))
            pairs = Counter(p for a in matrix for p in zip(a, a[1:]))
            self.assertEqual(len(pairs), len(r.ARMS)*(len(r.ARMS)-1))
            self.assertEqual(set(pairs.values()), {1})

    def test_repeated_faster_manuscript_cannot_outvote_a_regression(self):
        samples = []
        for key, blocks, ns in (("short", 2, 500000), ("long", 1, 1500000)):
            for index in range(blocks):
                for arm in ("stock", "ABCD"):
                    samples.append(dict(key=key, arm=arm, block=index, outcome="ok", passes=1,
                                        rss=42, state=10, ns=1000000 if arm=="stock" else ns))
        result = r.compare(samples, "ABCD")
        self.assertEqual([result[k] for k in ("n", "pairs", "slower", "percent")], [2, 3, 1, 0])
        samples[1]["outcome"] = "difference"
        self.assertEqual(r.compare(samples, "ABCD")["n"], 1)
        self.assertIsNone(r.compare(samples, "ABCD")["ci_percent"])
        with self.assertRaisesRegex(ValueError, "Repeated"):
            r.compare(samples+[samples[-1]], "ABCD")
