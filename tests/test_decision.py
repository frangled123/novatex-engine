# SPDX-License-Identifier: GPL-2.0-or-later
"""The offline scorer cannot promote a partial history or an unchanged hit."""
import unittest
from tools import decision as study


def observation(ns, **changes):
    return dict(dict(revision="A", edit="first", audit=2, ns=ns, proc=[[ns, 45, None]], passes=1,
                     fields=[1]*len(study.FIELDS), bytes="identical", diff=[]), **changes)


class DecisionTest(unittest.TestCase):
    def test_proof(self):
        ref, row = observation(10), observation(6)
        study.compare(ref, row, ["a", "b"])
        row["fields"][study.FIELDS.index("mapping")] = 0
        with self.assertRaises(ValueError):
            study.compare(ref, row, ["a", "b"])
        row["diff"] = ["mapping"]
        self.assertEqual(study.grade(row), "content")
        self.assertFalse(study.comparable(row, True))

    def test_eligibility(self):
        for x in [observation(1, error="exit"), observation(1, passes=0),
                  observation(1, diff=["positions"]), observation(1, modes=["fallback"])]:
            self.assertFalse(study.comparable(x, True))
        self.assertTrue(study.comparable(observation(1, edit="unchanged", passes=0)))
        self.assertTrue(study.comparable(observation(1, modes=["fallback"]), policy=True))
        sample = observation(1, diff=["font_resources"])
        self.assertFalse(study.comparable(sample))
        self.assertTrue(study.comparable(sample, True))

    def test_pairs(self):
        runs = [dict(arm=name, open=1, close=1, rows=[observation(duration)])
                for name, duration in (("stock", 10), ("run", 4), ("run", 4), ("stock", 10))]
        groups = {"block": {"jobs": dict(series="full", key="a", runs=runs, baseline=[{}])}}
        self.assertEqual(study.paired(groups, "run")["mean"], 2)
        self.assertEqual(study.paired(groups, "run", audit=True)["mean"], 1.75)
        runs[2]["rows"][0]["error"] = "exit"
        self.assertIsNone(study.paired(groups, "run"))
