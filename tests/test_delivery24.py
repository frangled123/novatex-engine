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

    def test_each_frozen_pdf_and_its_revision_are_bound(self):
        for key in ("logbook", "test1"):
            for field, slot in (("audit", 3), ("controls", 0)):
                for other in ("0"*64, self.cases[key][field][1][slot]):
                    doc = deepcopy(self.cases[key])
                    doc[field][0][slot] = other
                    with self.subTest(key=key, field=field, digest=other), self.assertRaises(ValueError):
                        results24.validate_case(doc)
            doc = deepcopy(self.cases[key])
            for field in ("controls", "audit", "launches"):
                doc[field].pop()
            with self.assertRaises(ValueError):
                results24.validate_case(doc)
        prior = self.data["pilot"]["routes"]
        results24.validate_case(prior, pilot=True)
        with self.assertRaises(ValueError):
            results24.validate_case(prior)

    def test_raw_pair_requires_historical_stock_but_clean_can_differ(self):
        doc = self.cases["active"]
        audit = doc["audit"][0]
        def row(role, pdf, evidence):
            tag, writes, reads, inventory, visual, pages, files, warnings, outputs = evidence
            return dict(arm=role, edit=audit[0], revision=audit[1], pdf=pdf, evidence=tag,
                        write_order=writes, all_reads=reads, inventory=inventory, visual=visual,
                        pages=pages, generated=files, warnings=warnings, outputs=outputs, passes=len(reads))
        _, clean, stock = doc["controls"][0]
        rows = [row("clean", "a"*64, clean), row("stock", audit[3], stock),
                row("checkpoint", audit[3], stock)]
        rows[-1].update(bytes="identical", samples=[
            dict(s, resume=0, reason="dynamic", candidate=True) for s in doc["launches"][0]])
        raw = dict(index=doc["index"], group=doc["group"], rows=rows, audit=[audit])
        results24.validate_case(results24.decisions(raw), frozen=False)
        rows[1]["pdf"] = "b"*64
        rows[-1]["bytes"] = "xref-id-only"
        with self.assertRaises(ValueError):
            results24.decisions(raw)

    def test_frozen_inventory_does_not_accept_partial_or_mixed_results(self):
        for k in (*results24.IDENTITY, *results24.SERIES, "tail", "pilot"):
            data = self.data.copy()
            del data[k]
            with self.subTest(missing=k), self.assertRaises(ValueError):
                results24.summarize(data)
        for k in (*results24.SERIES, "tail"):
            items = self.data[k]
            for other in ([], items[:-1], items + items[:1], items[::-1]):
                with self.subTest(series=k), self.assertRaises(ValueError):
                    results24.summarize(self.data | {k: other})
        builds = self.data["builds"]
        for k in builds:
            with self.subTest(build=k), self.assertRaises(ValueError):
                results24.summarize(self.data | {"builds": builds | {k: "0"*64}})
        for patch in (dict(binary=builds["current"]), dict(format="a"*64), dict(host=["Linux"]),
                      dict(trees=self.data["trees"][::-1]), dict(cold=self.data["repeat"]),
                      dict(builds=builds | dict(stock=builds["current"], current=builds["stock"]))):
            with self.assertRaises(ValueError):
                results24.summarize(self.data | patch)

    def test_new_trial_can_time_one_project_with_a_different_clean_id(self):
        doc = deepcopy(self.cases["routes"])
        doc["controls"][0][0] = "f"*64
        trial = self.data | dict(cases=self.cases | {"routes": doc}, pilot={}, tail=[],
                                 warm=[self.data["warm"][1]], cold=[], repeat=[])
        self.assertEqual(results24.summarize(trial, frozen=False)["warm"]["session"]["ABauto"]["n"], 1)
        with self.assertRaises(ValueError):
            results24.summarize(trial)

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

    def test_timed_launch_cannot_invent_costs_or_states(self):
        routes = next(g for g in self.data["warm"] if g["id"] == "routes")
        def reject(slot, value, action="try"):
            group = deepcopy(routes)
            launch = next(s for _, runs, _ in group["rounds"] for s in runs if len(s) > 2 and s[3] == action)
            launch[slot] = value
            with self.subTest(slot=slot, value=value, action=action), self.assertRaises(ValueError):
                results24.validate_timing(group, self.cases, measure24.ARMS, False, False)
        for slot in (7, 8, 9, 10):
            for value in (10**16, -1, True, 1.5):
                reject(slot, value)
        for slot, value in ((3, "recheck"), (3, "refused"), (5, None), (5, "bogus"), (6, 0),
                            (11, 1), (12, 1)):
            reject(slot, value)
        reject(3, "try", "full")
        reject(0, "off", "full")
        reject(8, 0, "full")
        reject(12, False, "full")
        for arm in ("ABZ", "ABKZ", "ABZLD", "ABfixed", "ABauto"):
            group = deepcopy(routes)
            row = next(r for r in group["blocks"][0]["steps"][0] if r[0] == arm)
            row[6] += 1
            with self.subTest(arm=arm), self.assertRaises(ValueError):
                results24.validate_timing(group, self.cases, measure24.ARMS, False, False)

    def test_nested_clocks_and_close_without_boundary(self):
        launch = ["fresh", 10, "fresh", "try", None, None, 0, 0, 60, 40, 20, 0, True, False, "off"]
        def check(path):
            return results24.validate_launch(path, launch, "ABauto", measure24.FLAGS, 100)
        self.assertEqual(check("F"), 60)
        launch[10] = 50
        self.assertEqual(check("no-boundary"), 60)
        with self.assertRaises(ValueError):
            check("F")
        launch[10] = 61
        with self.assertRaises(ValueError):
            check("no-boundary")
        launch[8:11] = 101, 0, 0
        with self.assertRaises(ValueError):
            check("F")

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
