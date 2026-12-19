# SPDX-License-Identifier: GPL-2.0-or-later
from copy import deepcopy
import unittest
from unittest.mock import patch

from tools import corpus24, measure24, results24


class IndependentEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = results24.read(corpus24.prior.DATA/"delivery24.json")
        cls.cases = cls.data["cases"]

    def test_prescreen_keeps_failures_and_duplicate_decisions(self):
        record = corpus24.registration()
        self.assertEqual(sum(not row[0] for row in record["screen"].values()), 38)
        self.assertEqual(set(record["excluded"]), {"technote", "liftarm", "subeqn"})
        self.assertEqual([k for k, v in record["entries"].items() if v["group"] == "prescreened"],
                         ["l3news09"])
        self.assertEqual({k for k, v in record["entries"].items() if v["group"] == "external"},
                         {"calligraphy", "test1"})

    def test_previous_population_and_pass_evidence(self):
        results24.check_history(self.data)
        self.assertEqual(sum(bool(v["failed"]) for v in self.cases.values()), 6)
        self.assertEqual(self.data["arms"], list(measure24.ARMS))
        self.assertEqual([p["id"] for p in self.data["warm"]],
                         ["tide", "routes", "logbook", "active", "literature", "calligraphy", "test1"])
        self.assertEqual(self.data["tail"], ["logbook", "test1"])
        self.assertEqual({p["id"] for p in self.data["repeat"]}, {"tide", "routes"})
        self.assertEqual({p["id"] for p in self.data["cold"]}, {"tide", "caption"})
        for category in ("warm", "cold", "repeat"):
            for item in self.data[category]:
                results24.validate_timing(item, self.cases, measure24.ARMS,
                                          category == "cold", category == "repeat")

    def test_omitted_history_is_rejected(self):
        cases = self.cases.copy()
        cases.pop("logbook")
        with self.assertRaises(ValueError):
            results24.check_history(self.data | {"cases": cases})

    def test_inherited_initialization_cannot_count_as_a_load(self):
        doc = deepcopy(self.cases["logbook"])
        init = doc["launches"][0][0]["init"]
        reused = next(x for seq in doc["launches"] for x in seq if x["layout"] == "inherited")
        reused["init"] = init
        with self.assertRaises(ValueError):
            results24.validate_case(doc)

    def test_negative_decision_requires_an_actual_denial(self):
        doc = deepcopy(self.cases["routes"])
        record = next(s for seq in doc["launches"] for s in seq if s["choice"] == "full")
        record["cause"] = "replaced"
        with self.assertRaises(ValueError):
            results24.validate_case(doc)

    def test_change_in_one_lua_or_recorder_event_is_visible(self):
        doc = deepcopy(self.cases["logbook"])
        doc["controls"][0][2][2][0][3] += 1
        with self.assertRaises(ValueError):
            results24.validate_case(doc)

    def test_timed_suppression_cannot_borrow_unrelated_evidence(self):
        group = deepcopy(next(g for g in self.data["warm"] if g["id"] == "routes"))
        launch = next(s for _, runs, _ in group["rounds"] for s in runs if len(s) > 2 and s[3] == "full")
        launch[4] = "unrelated"
        with self.assertRaises(ValueError):
            results24.validate_timing(group, self.cases, measure24.ARMS, False, False)

    def test_stateless_executor_forbids_ambient_or_hidden_recovery(self):
        for name in measure24.FLAGS:
            runner = measure24.Full(name)
            with patch.object(measure24.v.study, "execute") as execute:
                with self.assertRaises(ValueError):
                    runner([], None, {"NOVATEX_CHECKPOINT_FD": "4"}, None, {})
                execute.assert_not_called()
                execute.return_value = dict(ns=1, rss=1, resume=1), b"", 1
                with self.assertRaises(ValueError):
                    runner([], None, {}, None, {})
                self.assertEqual(execute.call_args.kwargs["pass_fds"], ())
                self.assertFalse(runner.history)

    def test_stateless_claim_may_not_use_any_holder(self):
        for name in measure24.FLAGS:
            for mode in ("B", "I", "previous-denial"):
                with self.assertRaises(ValueError):
                    results24.validate_launch(mode, ["exec", 1], name, measure24.FLAGS)

    def test_reversal_pass_timing_and_published_bytes_are_bound(self):
        def rejected(item):
            with self.assertRaises(ValueError):
                results24.validate_timing(item, self.cases, measure24.ARMS, False, False)
        group = self.data["warm"][0]
        changed = deepcopy(group)
        changed["blocks"][1]["steps"][0].reverse()
        rejected(changed)
        changed = deepcopy(group)
        changed["rounds"][0][0][0] = 0
        rejected(changed)
        changed = deepcopy(group)
        changed["rounds"][0][2] = "0"*64
        rejected(changed)
        changed = deepcopy(group)
        changed["receipts"][0][2].pop()
        rejected(changed)
