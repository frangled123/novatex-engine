# SPDX-License-Identifier: GPL-2.0-or-later
from copy import deepcopy
import io
import json
from pathlib import Path
import unittest

from tools import frame_results as results
from tools import delivery_plan as plan


def history():
    # No probes in the measured programs. One short fallback per reference.
    def build(digit, audit):
        return dict(binary=digit*64, ledger="b"*64, audit=audit,
                    inputs=dict(reference="a"*64, format="c"*64, files={"test": "e"*64}))
    refs = [[str(i)*64, 1, 25, str(i+1)*64, "f"*64] for i in range(4)]
    checked, measured, costs = [], [], {}
    for role in ("clean", "stock", "checkpoint"):
        for i, label in enumerate(plan.PHASES):
            checked.append(dict(arm=role, edit=label, revision=refs[i][0], pages=1, passes=1,
                                samples=[dict(resume=0, reason="test")], bytes="identical",
                                pdf="f"*64, evidence="d"*64))
    for block in (0, 1):
        costs[str(block)] = {a: dict(open=1, close=0 if a in results.STATELESS else 2) for a in results.ARMS}
        for i, order in enumerate(plan.schedule(0, block, results.ARMS)):
            for arm in order:
                measured.append(dict(key="work", revision=refs[i][0], block=block, phase=plan.PHASES[i],
                                     arm=arm, ns=100, passes=1, guard_ns=0, publish_ns=5, repeat_ns=0,
                                     state=0, rss=4, outcome="ok", pages=1, visual=refs[i][3], warnings=[],
                                     evidence="d"*64, generated={}, outputs={}, final_read=["input"],
                                     published=refs[i][4], pdf_sha256=refs[i][4], write_order=["pdf"],
                                     passes_detail=[[90, "full", None]], bytes="identical"))
    group = dict(id="work", index=0, group="test", completed=True, overhead=costs,
                 edits=plan.PHASES, references=refs, rows=measured)
    report = dict(engine=build("1", False), legacy=build("2", False), isolated=True, finished=True,
                  arms=list(results.ARMS), cold=False, groups=[group], format="c"*64, trees=[], arch="test")
    proof = dict(build=build("3", True), complete=True,
                 results=dict(work=dict(completed=True, rows=checked, group="test")))
    return report, proof


class FrameHistory(unittest.TestCase):
    def test_published_kernel_corpus_keeps_both_old_and_new_supplements(self):
        data = results.base.load(Path(__file__).resolve().parents[1]/"benchmarks/general/frames.json")
        results.validate(data)
        self.assertEqual([g["index"] for g in data["warm"]], list(range(29)))
        verified = [g for g in data["warm"] if not g["failed"]]
        self.assertEqual(len(verified), 23)
        self.assertEqual(sum(len(g["audit"]) for g in verified), 137)
        self.assertEqual(sum(len(g["rounds_ns"]) for g in verified), 1840)
        self.assertEqual(sum(len(g["rounds_ns"]) for g in data["cold"]), 80)
        self.assertEqual({g["id"] for g in data["warm"] if g["failed"]},
                         {"bxguide", "amsguide", "xiaoshan", "tianqing", "leading", "ams-book"})
        groups = results.cohorts(verified)
        old = {g["id"] for g in groups["prior"]}
        self.assertEqual(len(old), 22)
        self.assertTrue({"ams-sub", "encoding"} <= old)
        self.assertEqual([g["id"] for g in groups["supplement"]], ["vertical"])
        self.assertEqual(groups["held"], [])
        changed = deepcopy(data)
        changed["warm"][0]["rounds_ns"][0][0] *= 1000
        with self.assertRaises(ValueError):
            results.validate(changed)

    def test_dispatch_results_preserve_arm_order_and_pass_cost(self):
        raw, proof = history()
        data = results.export([raw], [proof])
        sink = io.StringIO()
        results.base.save(data, sink)
        self.assertEqual(json.loads(sink.getvalue()), data)
        self.assertEqual(data["warm"][0]["rounds_ns"], [[90]]*80)
        for case in ("swapped", "unowned", "disposal", "pass", "missing"):
            modified = deepcopy(data)
            group = modified["warm"][0]
            first = group["blocks"][0]
            if case == "swapped":
                first["steps"][0].reverse()
            elif case == "unowned":
                next(row for row in first["steps"][0] if row[0] == "FSD")[9][0] = "no-aux"
            elif case == "disposal":
                first["costs"][results.ARMS.index("ABFSD")][1] = 0
            elif case == "pass":
                group["rounds_ns"][0] = [96]
            else:
                group["rounds_ns"].pop()
            with self.subTest(case=case), self.assertRaises(ValueError):
                results.validate(modified)

    def test_no_instrumented_or_mismatched_raw_inputs(self):
        raw, proof = history()
        for case in ("identity", "class", "recovery", "instrumented", "earlier"):
            changed = deepcopy(raw)
            if case == "identity":
                changed["engine"]["inputs"]["reference"] = "7"*64
            elif case == "class":
                changed["groups"][0]["group"] = "supplement"
            elif case == "recovery":
                next(row for row in changed["groups"][0]["rows"] if row["arm"] == "FD")["state"] = 1
            elif case == "instrumented":
                changed["engine"]["audit"] = True
            else:
                changed["legacy"]["audit"] = True
            with self.subTest(case=case), self.assertRaises(ValueError):
                results.export([changed], [proof])

    def test_inherited_macro_counts_follow_their_own_pass(self):
        item = dict(failed=None, activity=[[9, 21, 18, 16, 2, 4, 2, 6, 2, 3, 5, 12]],
                    audit=[["tail", "doc", 2, "pdf", "reads", [["B", 1, 0, 0, 10, [6, 4, 1, 3, 2, 1], None]]]])
        results.check_activity(item)
        for wrong in ([], [None], [[3] + item["activity"][0][1:]]):
            with self.assertRaises(ValueError):
                results.check_activity(item | dict(activity=wrong))
