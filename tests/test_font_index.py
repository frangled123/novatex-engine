# SPDX-License-Identifier: GPL-2.0-or-later
import unittest
from unittest.mock import patch

from tools import bench_font_index as index


class FileResolver(unittest.TestCase):
    def test_unreviewed_input_or_existing_index_keeps_original(self):
        choose = index.select
        raw = index.startup.MATH
        self.assertEqual(choose(raw, "empty", False), "disabled")
        self.assertEqual(choose(raw, "empty", True), "file-only")
        self.assertEqual(choose(raw, "generic", True), "existing-index")
        self.assertEqual(choose(index.revision("edit"), "edit", True), "existing-index")
        self.assertEqual(choose(raw + br"\setmainfont{Other}", "empty", True), "unreviewed-source")
        with patch.object(index.startup, "MATH", b"other"):
            self.assertEqual(choose(b"other", "empty", True), "unreviewed-source")

    def test_different_font_file_same_image_rejected(self):
        row = dict(source_sha256="a", pages=[], used=["x"], glyphs={}, passes=1, aux={})
        with self.assertRaisesRegex(ValueError, "used"):
            index.verify({"reference": (row, []), "on": ({**row, "used": ["y"]}, [])}, "generic")

    def test_repeated_reads_do_not_count_as_removing_a_font(self):
        row = dict(source_sha256="a", pages=[], used=["x"], glyphs={}, passes=1, aux={},
                   decision="file-only", font_paths=2, font_reads=10)
        with self.assertRaisesRegex(ValueError, "reduction"):
            index.verify({"reference": (row, []), "on": ({**row, "font_reads": 2}, [])}, "empty")

    def test_smoke_without_a_reduction_requires_a_verified_original_retry(self):
        row = dict(source_sha256="a", pages=[], used=["x"], glyphs={}, passes=1, aux={},
                   decision="disabled", index_config=False, font_paths=2, font_reads=2)
        rows = {"reference": (row, []), "on": (dict(row, decision="file-only", index_config=True), [])}
        record = {}
        index.assess(rows, "empty", record, True, lambda: (dict(row), []))
        self.assertEqual(record["qualification"], "full-fallback")
        self.assertEqual(record["fallback"]["differences"], [])
        with self.assertRaises(index.NoReduction):
            index.assess(rows, "empty", {}, False, lambda: self.fail("unexpected retry"))
        for bad in (dict(row, glyphs={"x": 1}), dict(row, index_config=True)):
            with self.assertRaises(ValueError):
                index.assess(rows, "empty", {}, True, lambda: (bad, []))
        rows["on"][0]["used"] = ["other"]
        with self.assertRaisesRegex(ValueError, "used"):
            index.assess(rows, "empty", {}, True, lambda: self.fail("masked a changed font"))

    def test_total_includes_checks_and_separate_creation_cost(self):
        row = dict(ms=13, including_generic_ms=30, pdf_ready_ms=10, setup_ms=1,
                   scan_ms=1, fingerprint_ms=1, materialize_ms=1, engine_ms=6, verify_ms=3)
        group = {key: dict(rows=dict(reference=row, on={**row, "ms": 17})) for key in index.PHASES}
        small = index.totals([group])["generic"]["on"]
        self.assertEqual(small["including_generic"]["p50_ms"], 30)
        self.assertNotIn("ratio", small)
        big = index.totals([group]*30)["generic"]["on"]
        self.assertEqual(big["delta"]["ci95_ms"], [-4, -4])
        self.assertLess(big["ratio"]["median"], 1)
