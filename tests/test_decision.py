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

    def test_incomplete_and_mislabelled(self):
        with self.assertRaisesRegex(ValueError, "incomplete screen"):
            study.validate_population({})
        with self.assertRaisesRegex(ValueError, "incomplete timed panel"):
            study.validate_times({}, {})
        with self.assertRaisesRegex(ValueError, "revision mismatch"):
            study.compare(observation(3), observation(2, revision="B"), ["a", "b"])
        with self.assertRaisesRegex(ValueError, "missing proof"):
            study.compare(observation(3), dict(revision="A", edit="first"), ["a", "b"])

    def test_no_credit_for_zero_pass_edit_or_lost_history(self):
        jobs = [dict(arm=a, rows=[observation(10), observation(10, edit="undo")]) for a in study.HISTORY]
        jobs[2]["rows"][1]["passes"] = 0
        groups = {"case": dict(revisions=[["first", "A"], ["undo", "A"]], jobs=jobs, prior=None,
                               hashes=["a", "b"])}
        stats, _ = study.screen(groups)
        self.assertEqual(stats["retex"]["changed_no_run"], 1)
        self.assertEqual(stats["retex"]["strict"], 1)
        self.assertEqual(stats["retex"]["complete"], 0)
        jobs[2]["rows"].pop()
        with self.assertRaisesRegex(ValueError, "unexplained lost"):
            study.screen(groups)

    def test_failed_cost_includes_wall_but_no_invented_output(self):
        row = observation(2_000_000_000, error="exit", proc=[], passes=None)
        jobs = dict(series="full", runs=[dict(arm="stock", open=1_000_000_000, close=0, rows=[row])])
        costs = study.costs({"block": dict(jobs=jobs)}, "full")["stock"]
        self.assertEqual((costs["elapsed_s"], costs["strict"], costs["failures"]), (3.0, 0, 1))
        self.assertIsNone(costs["first_ms"])
        self.assertIsNone(costs["max_rss_kib"])

    def test_public_replay(self):
        history = study.read(study.DATA/"screen.json")
        times = study.read(study.DATA/"timed.json")
        study.validate_population(history)
        stats, rejected = study.screen(history)
        study.validate_times(times, history)
        self.assertEqual(len(rejected), 24)
        self.assertEqual(stats["stock"]["strict"], 462)
        self.assertEqual(stats["auto"]["fallback"], 7)
        self.assertIsNone(study.paired(times, "texres"))
        self.assertEqual(study.paired(times, "texres", relaxed=True)["n"], 4)
        self.assertEqual(study.paired(times, "auto", stage="body-only")["observations"], 42)
        self.assertEqual(study.paired(times, "auto", policy=True)["n"], 8)
        self.assertEqual(study.paired(times, "run", "withdraw")["mean"], 1.1085)
        probes = study.read(study.DATA/"probes.json")
        watch = probes["preview-dense"]["jobs"]
        edit = watch["rows"][1]
        preview = edit["seen"][0][1]
        self.assertNotEqual(preview, edit["pdf"])
        self.assertIn("missing-11", watch["tree"][preview]["types"])
        self.assertEqual(watch["tree"][edit["pdf"]]["types"], ["/Page"]*10)
        self.assertEqual(edit["diff"], [])
