# SPDX-License-Identifier: GPL-2.0-or-later
from copy import deepcopy
import io
import json
from pathlib import Path
import unittest

from tools import delivery_plan as plan, delivery_results as results


def attempt(arm, block, phase, index):
    return dict(key="book", revision=str(index), arm=arm, block=block, phase=phase, ns=100_000_000,
                passes=1, guard_ns=4, repeat_ns=0, publish_ns=3, rss=800, state=0,
                outcome="ok", passes_detail=[[76, "full", None]], pages=1, final_read=["fonts"],
                write_order=["book.pdf"], visual="figure", generated={"book.aux": "a"}, warnings=[],
                outputs={"book.pdf": 1}, evidence="1"*64, published="out", pdf_sha256="out", bytes="identical")


def book():
    refs, proof = [], []
    rows, costs = [], {}
    for i, phase in enumerate(plan.PHASES):
        refs.append([str(i), 1, 1, "figure"+str(i), "out"])
        proof.append([phase, str(i), 1])
    for b in (0, 1):
        costs[str(b)] = {a: dict(open=5_000_000, close=9_000_000) for a in plan.ARMS}
        for i, order in enumerate(plan.schedule(2, b)):
            rows.extend(dict(attempt(a, b, plan.PHASES[i], i), visual=refs[i][3]) for a in order)
    record = dict(id="book", group="study", index=2, edits=plan.PHASES, references=refs, rows=rows,
                  overhead=costs, completed=True)
    return record, proof


class Delivery(unittest.TestCase):
    def test_reject_unmatched_stored_builds_and_revisions(self):
        original = results.load(Path(__file__).resolve().parents[1]/"benchmarks/general/delivery.json")
        for path, bad in (
                (("builds", "isolated"), False), (("builds", "audit", "audit"), False),
                (("builds", "engine", "audit"), True), (("builds", "legacy", "audit"), True),
                (("builds", "audit", "inputs", "reference"), "f"*64),
                (("builds", "legacy", "inputs", "reference"), "f"*64),
                (("builds", "engine", "ledger"), "f"*64),
                (("cold", 0, "references"), []), (("cold", 0, "references", 0, 0), "f"*64),
                (("cold", 0, "references", 0, 1), 9), (("cold", 0, "group"), "other"),
                (("cold", 0, "index"), 41), (("cold", 1), original["cold"][0]),
                (("warm", 0, "edits", 1), "changed"), (("warm", 0, "references", 1, 1), 9),
                (("warm", 0, "references", 1, 3), original["warm"][0]["references"][0][3]),
                (("warm", 0, "references", slice(1, 3)), original["warm"][0]["references"][2:0:-1])):
            data = deepcopy(original)
            target = data
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = bad
            with self.subTest(path=path), self.assertRaises(ValueError):
                results.summarize(data)
        data = deepcopy(original)
        data["excluded"][0].update(id=data["cold"][0]["id"], revision=data["cold"][0]["references"][0][0])
        with self.assertRaises(ValueError):
            results.summarize(data)

    def test_raw_and_portable_reject_impossible_passes(self):
        raw, proof = book()
        abc = next(r for r in raw["rows"] if r["arm"] == "ABC")
        for detail in ([abc["ns"]*2, "full", None], [76, "body", None]):
            abc["passes_detail"] = [detail]
            with self.assertRaises(ValueError):
                results.compact(raw, proof, False)
        abc["passes_detail"] = [[76, "full", None]]
        raw["references"][1:3] = raw["references"][2:0:-1]
        with self.assertRaises(ValueError):
            results.compact(raw, proof, False)
        for path in ("I", "B"):
            record, checks = book()
            group = results.compact(record, checks, False)
            next(results.visits(group, "ABC", [0]))[9][0] = path
            with self.assertRaises(ValueError):
                results.check_group(group, plan.ARMS, False)

    def test_overlapping_guard_and_repeat_are_not_charged_twice(self):
        stock, abc = [attempt(a, 0, "first", 0) for a in ("stock", "ABC")]
        for row in (stock, abc):
            row.update(ns=74, repeat_ns=31, guard_ns=60, passes=2,
                       passes_detail=[[40, "full", None], [31, "full", None]])
        abc["passes_detail"][1][1] = "initial"
        plan.verified([stock, abc])
        for field, value in (("ns", 73), ("publish_ns", 4), ("repeat_ns", 30), ("guard_ns", 72),
                             ("phase", "edit")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                plan.verified([stock, dict(abc, **{field: value})])

    def test_unfinished_cold_run_only_records_the_rejected_prefix(self):
        arm = plan.schedule(0, 0, plan.COLD)[0][0]
        row = attempt(arm, 0, "first", 0)
        row.update(outcome="difference", differences=["recorded external inputs"])
        group = dict(id="book", index=0, completed=False, rows=[row])
        report = dict(finished=False, cold=True, groups=[group])
        proof = {"book": [["first", "0", 1]]}
        result = results.rejected_cold(report, {}, proof)
        self.assertEqual(result["attempts"][0][1:3], ["stock", "difference"])
        row["outcome"] = "ok"
        with self.assertRaises(ValueError):
            results.rejected_cold(report, {}, proof)

    def test_checked_in_history_covers_failures_holders_and_fresh_font_caches(self):
        path = Path(__file__).resolve().parents[1]/"benchmarks/general/delivery.json"
        data = results.load(path)
        self.assertTrue(data["builds"]["isolated"])
        self.assertEqual((len(data["warm"]), len(data["cold"])), (26, 4))
        self.assertEqual([g["id"] for g in data["excluded"]], ["bulletin"])
        self.assertEqual({g["index"] for g in data["warm"]}, set(range(26)))
        self.assertEqual(sum(g["failed"] is not None for g in data["warm"]), 4)
        self.assertEqual(data["builds"]["engine"]["inputs"], data["builds"]["audit"]["inputs"])
        self.assertFalse(data["builds"]["engine"]["audit"])
        self.assertTrue(data["builds"]["audit"]["audit"])
        for group in data["warm"]:
            results.check_group(group, plan.ARMS, False)
        for group in data["cold"]:
            results.check_group(group, plan.COLD, True)
            match, = [g for g in data["warm"] if g["id"] == group["id"]]
            self.assertEqual(group["references"][0], match["references"][0][:2])
        holdouts = [g for g in data["warm"] if g["group"] == "new"]
        self.assertEqual(len(holdouts), 2)
        states = {row[9][0] for g in holdouts for row in results.visits(g, "ABC", [1, 2, 3])}
        self.assertEqual(states, {"B", "unknown-output"})
        modified = deepcopy(holdouts[0])
        sample = next(results.visits(modified, "ABC", [1]))
        sample[-1] = "damaged"
        with self.assertRaises(ValueError):
            results.check_group(modified, plan.ARMS, False)

    def test_isolate_external_pipes_without_changing_tex_font_cache(self):
        root = Path("lab")
        cache = str(root/"cache")
        env = dict(TEXMFVAR=cache, TEXMFCACHE=cache, XDG_CACHE_HOME=cache)
        other = plan.external_environment(env, root)
        self.assertEqual(env["XDG_CACHE_HOME"], cache)
        self.assertEqual(other, dict(env, XDG_CACHE_HOME=str(root/"control")))
        with self.assertRaises(ValueError):
            plan.external_environment(dict(env, TEXMFVAR="other"), root)

    def test_portable_blocks_retain_every_attempt_and_cost(self):
        raw, proof = book()
        packed = results.compact(raw, proof, False)
        record = dict(fields=list(results.FIELDS), warm=[packed], cold=[])
        buf = io.StringIO()
        results.save(record, buf)
        self.assertEqual(json.loads(buf.getvalue()), record)
        packed["blocks"][0]["costs"][plan.ARMS.index("ABC")][1] = 0
        with self.assertRaises(ValueError):
            results.check_group(packed, plan.ARMS, False)

    def test_reverse_blocks_and_disposal_cost(self):
        for arms in (plan.ARMS, plan.COLD):
            for index in range(len(arms)):
                for a, b in zip(plan.schedule(index, 0, arms), plan.schedule(index, 1, arms)):
                    self.assertEqual(a[::-1], b)
                    self.assertCountEqual(a, arms)
        item, proof = book()
        group = results.compact(item, proof, False)
        results.check_group(group, plan.ARMS, False)
        total = results.comparison([group], plan.ARMS, [0, 1, 2, 3])["ABC"]
        self.assertEqual(total["pairs"], 2)
        self.assertEqual(total["ms"][1], 414)
        for stages, expected in (([0], 105), ([1], 100), ([2, 3], 104.5)):
            self.assertEqual(results.comparison([group], plan.ARMS, stages)["AB"]["ms"][1],
                             expected)
        group["blocks"][1]["steps"][0].reverse()
        with self.assertRaises(ValueError):
            results.check_group(group, plan.ARMS, False)

    def test_unmatched_evidence_or_unpaid_overhead(self):
        base, proof = book()
        for key, value in (("evidence", "x"), ("published", "old"), ("final_read", ["missing"]),
                           ("phase", "third"), ("writes", []), ("revision", "5"), ("bytes", "other"),
                           ("passes_detail", [[76, "initial", None]]), ("ns", 0), ("guard_ns", 100_000_001)):
            group = deepcopy(base)
            row = next(r for r in group["rows"] if r["arm"] == "ABC")
            row["write_order" if key == "writes" else key] = value
            with self.subTest(field=key), self.assertRaises(ValueError):
                results.compact(group, proof, False)
        base["overhead"]["1"]["oldA"]["close"] = 0
        with self.assertRaises(ValueError):
            results.compact(base, proof, False)

    def test_changed_external_trace_cannot_improve_performance(self):
        record, proof = book()
        row = next(r for r in record["rows"] if r["arm"] == "snap")
        row.update(ns=80, guard_ns=0, final_read=["other"], outcome="external-trace")
        group = results.compact(record, proof, False)
        self.assertIsNone(results.comparison([group], plan.ARMS, [0])["snap"])
        self.assertIsNotNone(results.comparison([group], plan.ARMS, [1])["snap"])
        row.update(outcome="ok")
        with self.assertRaises(ValueError):
            results.compact(record, proof, False)

    def test_failed_reference_needs_three_matching_arms(self):
        item = dict(completed=True, unsupported="missing-input",
                    rows=[dict(arm=arm, revision="x", edit="seed", outcome="missing-input")
                          for arm in ("clean", "stock", "checkpoint")])
        results.audit(item)
        item["rows"][2]["outcome"] = "different"
        with self.assertRaises(ValueError):
            results.audit(item)
        item["rows"].pop()
        with self.assertRaises(ValueError):
            results.audit(item)

    def test_final_recorder_cannot_certify_earlier_external_passes(self):
        stock, snap = [attempt(a, 0, "first", 0) for a in ("stock", "snap")]
        for r in (stock, snap):
            r.update(passes=2, repeat_ns=31, passes_detail=[[40, "full", None], [31, "full", None]])
        with self.assertRaises(ValueError):
            plan.verified([stock, snap])
        snap["outcome"] = "external-partial"
        plan.verified([stock, snap])
        snap["outputs"] = {"book.pdf": 3}
        with self.assertRaises(ValueError):
            plan.verified([stock, snap])
        snap["outcome"] = "external-trace"
        plan.verified([stock, snap])
        snap["arm"] = "ABC"
        snap["outcome"] = "ok"
        with self.assertRaises(ValueError):
            plan.verified([stock, snap])
