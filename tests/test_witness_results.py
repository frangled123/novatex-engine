# SPDX-License-Identifier: GPL-2.0-or-later
import copy
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest

from tools import witness_results as report, witness_corpus as corpus


class WitnessArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = report.base.load(corpus.DATA/"delivery23.json")

    def test_distinct_manuscripts_keep_all_old_failures(self):
        data = self.data
        report.validate(data)
        self.assertEqual(71, len(data["warm"]))
        self.assertEqual(6, sum(bool(g["failed"]) for g in data["warm"]))
        self.assertEqual(18, len(report.independent()))
        self.assertEqual("bulletin", data["excluded"][0]["id"])
        sources, selected, screen = corpus.registration()
        self.assertEqual(56, sum(not row[0] for row in screen["screen"].values()))
        self.assertIn("boundary", selected)
        self.assertNotIn("boundary", [g["id"] for g in data["warm"]])
        self.assertEqual(len(set(s["digest"] for s in sources.values())), len(sources))
        self.assertEqual(set(report.ARMS), set(data["arms"]))
        self.assertEqual(len(set(report.ARMS)), 12)
        self.assertEqual(report.MODAL, data["controls"]["ABZ"].keys())

    def test_witness_manifest_preserves_public_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"input.json"
            path.write_bytes(b"{}\r\n")
            self.assertEqual(corpus.read(path, sha256(b"{}\n").hexdigest()), {})
            with self.assertRaises(RuntimeError):
                corpus.read(path, "a"*64)
            item = dict(source="input.json", digest=sha256(b"{}\n").hexdigest(), tree="source")
            with self.assertRaises(RuntimeError):
                corpus.content({"source": path.parent}, item)
            item.update(source="../input.json")
            with self.assertRaises(RuntimeError):
                corpus.content({"source": path.parent}, item)

    def test_all_reads_and_closes_are_bound_to_a_delivery(self):
        for table in ("warm", "cold", "repeats"):
            template = self.data[table][0]
            original = next(g for g in self.data["warm"] if g["id"] == template["id"])

            def check(item):
                report.validate_group(item, original if table != "warm" else item, table == "cold")

            fresh = copy.deepcopy(template)
            fresh["blocks"][0]["steps"][0][0][2] += 1
            check(fresh)
            for change in (lambda d: d.__setitem__(0, d[0][:16]+"f"*48),
                           lambda d: d[1].reverse(),
                           lambda d: d[2][0].__setitem__(1, "f"*64),
                           lambda d: d[2].pop(),
                           lambda d: d.__setitem__(3, "f"*64),
                           lambda d: d.__setitem__(4, "f"*64),
                           lambda d: d[6].clear(),
                           lambda d: d[7].append("unknown"),
                           lambda d: d[8].clear()):
                altered = copy.deepcopy(template)
                for index in (0, len(altered["references"])):
                    change(altered["receipts"][index])
                with self.assertRaises(ValueError):
                    check(altered)
            altered = copy.deepcopy(template)
            altered["rounds_ns"][0].append(1)
            with self.assertRaises(ValueError):
                check(altered)
            altered = copy.deepcopy(template)
            altered["launches"][0][0][2] = "inherited"
            with self.assertRaises(ValueError):
                check(altered)

    def test_detached_counter_or_inherited_startup_cannot_count_as_fresh(self):
        item = next(g for g in self.data["warm"] if g["id"] == "caption")
        for index in (1, 2, 3, 5):
            result = copy.deepcopy(item["activity"])
            result[0][1][0][index] = None
            with self.assertRaises(ValueError):
                report.check_activity(item["audit"], result, report.JOINT)
        rows = copy.deepcopy(item["activity"])
        self.assertEqual(rows[1][1][0][0][2], "inherited")
        rows[1][1][0][0][2] = "fresh"
        with self.assertRaises(ValueError):
            report.check_activity(item["audit"], rows, report.JOINT)
        with self.assertRaises(ValueError):
            report.dispatch("B", "ABZ", [True, True, "inherited", "off", None, 0])

    def test_impossible_skipped_pages_fail_full_validation(self):
        data = copy.deepcopy(self.data)
        data["controls"]["ABZ"]["caption"][0][1][5][0][5][2] += 100
        with self.assertRaises(ValueError):
            report.validate(data)

    def test_prefix_accounting_in_joint_and_independent_modes(self):
        warm = next(g for g in self.data["warm"] if g["id"] == "caption")
        for mode, (audit, activity) in [(report.JOINT, (warm["audit"], warm["activity"])),
                                        ("ABZ", self.data["controls"]["ABZ"]["caption"])]:
            for revision, index, field, value in (
                    (0, 0, 0, 1), (0, 0, 1, 1), (0, 0, 2, 1),
                    (0, 1, 1, 1), (0, 1, 2, 1),
                    (1, 0, 0, -1), (1, 0, 0, 10**9), (1, 0, 1, 0), (1, 0, 1, 10**9),
                    (1, 0, 2, 1), (1, 0, 3, 0), (1, 0, 4, 101), (1, 0, 5, 0), (1, 0, 5, True)):
                with self.subTest(mode=mode, revision=revision, index=index, field=field, value=value):
                    altered = copy.deepcopy(audit)
                    altered[revision][5][index][5][field] = value
                    with self.assertRaises(ValueError):
                        report.check_activity(altered, activity, mode)
            for field, value in ((1, -1), (1, 3), (2, 0), (2, -1), (3, 20), (4, 0), (4, 1 << 25)):
                with self.subTest(mode=mode, field=field, value=value):
                    altered = copy.deepcopy(audit)
                    altered[1][5][0][field] = value
                    with self.assertRaises(ValueError):
                        report.check_activity(altered, activity, mode)

    def test_restored_boundary_is_stable_until_popped(self):
        warm = next(g for g in self.data["warm"] if g["id"] == "field")
        for field in (0, 1, 2):
            checks = copy.deepcopy(warm["audit"])
            work = checks[2][5][0][5]
            work[field] -= 1
            work[field+3] += 1
            with self.assertRaises(ValueError):
                report.check_activity(checks, warm["activity"], report.JOINT)
        checks = copy.deepcopy(warm["audit"])
        checks[2][5][0][4] += 1
        with self.assertRaises(ValueError):
            report.check_activity(checks, warm["activity"], report.JOINT)

    def test_seed_and_fallback_cannot_supply_a_body(self):
        audit, activity = self.data["controls"]["ABZ"]["caption"]
        for label, lines in (("B", 1), ("I", 1)):
            changed = copy.deepcopy(audit)
            seed = changed[0][5][1]
            seed[0], seed[5][1] = label, lines
            with self.assertRaises(ValueError):
                report.check_activity(changed, activity, "ABZ")
        counts = copy.deepcopy(activity)
        counts[0][1][1][1][report.EVENTS.index("captures")] = 1
        with self.assertRaises(ValueError):
            report.check_activity(audit, counts, "ABZ")
        fallback = next(g for g in self.data["warm"] if g["id"] == "code39")
        changed = copy.deepcopy(fallback["audit"])
        changed[0][5][0][3] = 1
        with self.assertRaises(ValueError):
            report.check_activity(changed, fallback["activity"], report.JOINT)

    def test_failures_preserve_their_actual_pass_details(self):
        for template in (g for g in self.data["warm"] if g["failed"]):
            with self.subTest(key=template["id"]):
                item = copy.deepcopy(template)
                row = item["blocks"][0]["steps"][0][0]
                row[2] += 1
                report.validate_group(item, item, False)
                times = item["rounds_ns"][0]
                if times:
                    times[0] = -1
                else:
                    times.append(1)
                with self.assertRaises(ValueError):
                    report.validate_group(item, item, False)
        group = next(g for g in self.data["warm"] if g["id"] == "xiaoshan")
        for field, value in ((3, 1), (4, -1), (6, 10**15), (7, 0), (8, 1), (9, ["B", "B"])):
            item = copy.deepcopy(group)
            item["blocks"][0]["steps"][0][0][field] = value
            with self.assertRaises(ValueError):
                report.validate_group(item, item, False)

    def test_failed_prefix_and_fallback_dispatch_survive_export(self):
        data = self.data
        originals = {g["id"]: g for g in data["warm"]}
        for mutate in (lambda a: a.pop(), lambda a: a[-1].update(outcome="ok"),
                       lambda a: a[-1].update(visual="0"*64), lambda a: a[-1]["write_order"].reverse(),
                       lambda a: a[-1]["passes_detail"][0].__setitem__(0, -1)):
            edited = copy.deepcopy(data["excluded"])
            mutate(edited[0]["attempts"])
            with self.assertRaises(ValueError):
                report.check_stopped({"excluded": edited}, originals)
        # Lexical fallbacks retain Z but must not get credit for K.
        report.dispatch("dynamic", "ABKZ", [True, False, "fresh", "off", None, 0])
        with self.assertRaises(ValueError):
            report.dispatch("dynamic", "ABKZ", [True, True, "fresh", "off", None, 0])
        # A real clock read retires an already-running worker.
        report.dispatch("dynamic", "ABKZ", [True, True, "fresh", "off", "clock-scan", 0])
        with self.assertRaises(ValueError):
            report.dispatch("F", "ABZ", [False, False, "off", "off", None, 0])
