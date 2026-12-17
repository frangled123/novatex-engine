# SPDX-License-Identifier: GPL-2.0-or-later
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from tools import canopy, check_canopy as check


class Canopy(unittest.TestCase):
    def test_edits_are_cumulative_and_only_the_image_changes_last(self):
        steps = list(canopy.revisions())
        self.assertEqual([k for k, _ in steps], ["first", "preamble", "early", "middle", "late", "external"])
        for (_, old), (_, new), name in zip(steps, steps[1:],
                                           ["main.tex", "field.tex", "balance.tex", "rounds.tex", "strip.png"]):
            self.assertEqual([p for p in old if old[p] != new[p]], [name])
        with tempfile.TemporaryDirectory() as space:
            folder = Path(space) / "project"
            self.assertEqual(canopy.stage(folder), folder / "main.tex")
            self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, steps[0][1])
            with self.assertRaises(FileExistsError):
                canopy.stage(folder)

    def test_only_enabled_successful_callbacks_may_emit_a_positive_marker(self):
        def verify(records, enabled=True):
            row = dict(passes=1, processes=[dict(tool="engine", experiments=records)])
            check.exp.check_sample("slots", row, enabled)

        marker = "NOVATEX_SLOTS_V1 23 0"
        verify([marker])
        verify([], False)
        for records in ([], [marker, marker], ["NOVATEX_SLOTS_V1 0 0"], ["NOVATEX_SLOTS_V1 23 1"],
                        ["NOVATEX_SLOTS_V1 1"], ["NOVATEX_ARGUMENT_V1 23 0"]):
            with self.subTest(records=records), self.assertRaises(RuntimeError):
                verify(records)
        with self.assertRaises(RuntimeError):
            verify([marker], False)

    def test_identical_visual_output_cannot_hide_changed_side_effects(self):
        ref = dict(warnings=["canopy"], glyphs=["a"], events="open\nclose\n", local_order=["a", "b"], passes=1)
        with patch.object(check.c.check_twins, "check_pair"), patch.object(check.c.bench, "differences",
                                                                         side_effect=lambda *_: []):
            for change in [dict(warnings=[]), dict(glyphs=["b"]), dict(events="close\nopen\n"),
                           dict(local_order=["b", "a"]), dict(passes=2)]:
                with self.subTest(change=change), self.assertRaisesRegex(ValueError, next(iter(change))):
                    check.base.compare(dict(reference=ref, on=dict(ref, **change)), dict(manifests={}), "")
