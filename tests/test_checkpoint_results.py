# SPDX-License-Identifier: GPL-2.0-or-later
from collections import Counter
from copy import deepcopy
import unittest

from tools import checkpoint_results as plan, verify_checkpoint as verify


def complete():
    group = dict(completed=True, index=0, id="example", rows=[],
                 references=[["old"], ["new"]], overhead={})
    for block in (0, 1):
        group["overhead"][str(block)] = {arm: dict(open=1, close=1) for arm in plan.ARMS}
        for i, order in enumerate(plan.schedule(0, block)):
            for arm in order:
                group["rows"].append(dict(key="example", block=block, phase=plan.PHASES[i],
                    arm=arm, ns=100_000, passes=1, resumed=0, evidence="all", final_read="fonts",
                    bytes="identical", revision=group["references"][i % 2][0], state=0, rss=2,
                    guard_ns=0, repeat_ns=0,
                    visual="pixels", warnings=[], generated={"main.aux": "hash"}, outputs={"main.pdf": 1},
                    write_order=["aux", "pdf"], outcome="ok"))
    return group


class TimingTests(unittest.TestCase):
    def test_reversed_balanced_delivery(self):
        for phase in range(4):
            adjacent = Counter()
            for i in range(8):
                order = plan.schedule(i, 0)[phase]
                self.assertEqual(plan.schedule(i, 1)[phase], order[::-1])
                self.assertEqual(set(order), set(plan.ARMS))
                adjacent.update(zip(order, order[1:]))
            self.assertEqual(len(adjacent), 56)
            self.assertEqual(set(adjacent.values()), {1})
        p = complete()
        plan.validate(p)
        self.assertEqual(plan.paired([p], plan.PHASES, True)["both"]["speed"], [1]*3)

    def test_corrupt_delivery_record_fails_closed(self):
        group = complete()
        for field, bad in (("passes", 0), ("resumed", 1), ("bytes", "other"), ("phase", "redo"),
                           ("revision", "wrong"), ("evidence", "bad"), ("final_read", "changed"),
                           ("write_order", ["pdf", "aux"]), ("ns", 0), ("guard_ns", -1),
                           ("warnings", ["lost ref"]), ("generated", {}), ("visual", "changed"),
                           ("outputs", {"main.pdf": 2}),
                           ("repeat_ns", 100_001), ("state", -1)):
            p = deepcopy(group)
            p["rows"][0][field] = bad
            with self.assertRaises(ValueError, msg=field):
                plan.validate(p)
        for change in (lambda rows: rows.pop(), lambda rows: rows.append(rows[0])):
            p = deepcopy(group)
            change(p["rows"])
            with self.assertRaises(ValueError):
                plan.validate(p)

    def test_incomplete_external_pair_cannot_enter_common_cohort(self):
        p = complete()
        row = next(r for r in p["rows"] if r["arm"] == "snap" and r["phase"] == "redo")
        row["outcome"] = "external-trace"
        with self.assertRaises(ValueError):
            plan.validate(p)
        row["write_order"].append("log")
        plan.validate(p)
        own = plan.paired([p], plan.PHASES)
        self.assertEqual(own["both"]["n"], 1)
        self.assertIsNone(own["snap"])
        self.assertIsNone(plan.paired([p], plan.PHASES, True)["both"])
        self.assertEqual(plan.trace_coverage(p["rows"]), {"redo": {"count": 1, "median_ms": 0.1}})

    def test_first_and_last_include_setup_and_release_once(self):
        p = complete()
        for costs in p["overhead"].values():
            costs["both"].update(open=30_001, close=90_001)
        for phase, expected in (("first", .13), ("edit", .10), ("undo", .10), ("redo", .19)):
            self.assertEqual(plan.paired([p], (phase,))["both"]["ms"][1], expected)
        self.assertEqual(plan.paired([p], plan.PHASES)["both"]["ms"][1], .13)
        self.assertEqual(plan.paired([p], plan.PHASES[1:])["both"]["ms"][1], .13)

    def test_cannot_mix_different_builds_or_dropped_phases(self):
        engine = {"audit": False, "inputs": {"reference": "same"}}
        report = dict(finished=True, engine=engine, v2=engine, external="fixed", arch="x86_64",
                      format="fmt", trees=["dist"], groups=[complete()])
        with self.assertRaises(ValueError):
            plan.analyze([report, report])
        other = deepcopy(report)
        project = other["groups"][0]
        project.update(id="other", index=8)
        for row in project["rows"]:
            row["key"] = "other"
        for key, value in (("format", "changed"), ("arch", "arm64"), ("trees", []),
                           ("external", "other"), ("finished", False),
                           ("engine", dict(engine, audit=True)), ("v2", dict(engine, binary="other"))):
            with self.assertRaises(ValueError, msg=key):
                plan.analyze([report, dict(other, **{key: value})])
        project["rows"].pop()
        with self.assertRaises(ValueError):
            plan.analyze([report, other])

    def test_real_edit_and_retirement_are_required(self):
        p = complete()
        del p["overhead"]["1"]["both"]["close"]
        with self.assertRaises(ValueError):
            plan.validate(p)
        p = complete()
        p["references"][1] = p["references"][0]
        for row in p["rows"]:
            row["revision"] = "old"
        with self.assertRaises(ValueError):
            plan.validate(p)
        with self.assertRaises(ValueError):
            plan.schedule(0, 2)

    def test_damaged_page_reference_or_structure_is_visible(self):
        bench = verify.g.bench
        model = {"aux": {"page": "1"}, "pages": [{}], "bookmarks": [1]}
        for key in bench.pdf_semantics.PAGE_FIELDS:
            damaged = deepcopy(model)
            damaged["pages"][0][key] = "injected"
            self.assertIn("p1 "+key, bench.differences(model, damaged))
        for field, changed in (("pages", []), ("aux", {}), ("bookmarks", [])):
            self.assertTrue(bench.differences(model, dict(model, **{field: changed})))
