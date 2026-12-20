# SPDX-License-Identifier: GPL-2.0-or-later
from copy import deepcopy
import csv
import tempfile
from pathlib import Path
import unittest

from tools import final25 as f


class Delivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = f.DATA/"round25"
        cls.subjects, cls.engine = f.registration()
        cls.proof = f.read(cls.folder/"audit25.json", "audit", False)
        f.validate(cls.proof)
        cls.cases = cls.proof["cases"]
        cls.main = f.read(cls.folder/"main25.json", "main", False)
        cls.header = f.header("main", cls.engine)

    def test_entire_audit(self):
        counts = f.tallies(self.cases.values())
        self.assertEqual((counts["accepted"], counts["rejected"]), (72, 6))
        self.assertEqual((counts["revisions"], counts["identical_clean"], counts["pages"]), (333, 333, 1666))
        self.assertEqual((counts["passes"], counts["body_projects"], counts["body_edits"]), (470, 41, 154))

    def test_all_frozen_timings(self):
        pairs = [["series", "project", "arm", "forward_ns", "reverse_ns"]]
        for name, size in (("main", 1152), ("repeat", 224), ("held", 224), ("empty", 28)):
            data = f.read(self.folder/(name+"25.json"), name, False)
            f.validate_series(data, self.proof, name, self.engine)
            self.assertEqual(sum(len(g["rounds"]) for g in data["groups"]), size)
            for key, arms in f.results.pairs(data).items():
                self.assertIn(key, f.bench.SETS[name])
                self.assertTrue(all(len(pair) == 2 and min(pair) > 0 for pair in arms.values()))
                pairs.extend([name, key, arm, *map(str, pair)] for arm, pair in arms.items())
        with (self.folder/"pairs.csv").open(newline="", encoding="ascii") as stream:
            self.assertEqual(list(csv.reader(stream)), pairs)

    def test_unregistered_copy_needs_trial(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"main25.json"
            path.write_bytes((self.folder/path.name).read_bytes()+b"\n")
            with self.assertRaisesRegex(ValueError, "frozen"):
                f.read(path, "main", False)
            data = f.read(path, "main", True)
            f.validate_series(data, self.proof, "main", self.engine)
            data["builds"]["bulk"] = data["builds"]["current"]
            with self.assertRaises(ValueError):
                f.validate_series(data, self.proof, "main", self.engine)

    def test_population_and_binary(self):
        for bad in (dict(self.proof, binary=self.main["builds"]["bulk"]),
                    dict(self.proof, cases={k: v for k, v in self.cases.items() if k != "xiaoshan"})):
            with self.assertRaises(ValueError):
                f.validate(bad)
        groups = self.main["groups"]
        for partial in (groups[:-1], [groups[1], *groups[1:]]):
            with self.assertRaises(ValueError):
                f.validate_series(dict(self.main, groups=partial), self.proof, "main", self.engine)

    def test_audit_work(self):
        for name in ("pdf", "pages", "sparse", "clock", "guard", "memory", "layout", "restore", "order"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                c = deepcopy(self.cases["logbook"])
                step = c["launches"][0][0]
                if name == "pdf":
                    c["audit"][0][3] = c["audit"][1][3]
                elif name == "pages":
                    c["audit"][0][5][0][5][-1] = c["audit"][0][2]+1
                elif name == "sparse":
                    step["dispatch"][1] -= 1
                    step["init"][1][1] -= 1
                elif name == "clock":
                    step["init"][0][3] = step["ns"]+1
                elif name == "guard":
                    step["validation"]["reap_ns"] = step["ns"]+1
                elif name == "memory":
                    step["validation"]["retained_bytes"] = 1 << 30
                elif name == "layout":
                    step["candidate"] = False
                elif name == "restore":
                    c["audit"][1][5][0][1] += 1
                else:
                    step["order"][2] += 1
                f.validate_case("logbook", c, self.subjects["logbook"])

    def test_renewal_never_authorizes_a_restore(self):
        for name in ("stale", "long", "clock", "third", "invented"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                c = deepcopy(self.cases["routes"])
                first, second = (seq[0] for seq in c["launches"][2:4])
                if name == "stale":
                    second["cause"] = "random-expansion"
                elif name == "long":
                    first["extension"][2] = first["select_ns"]+1
                elif name == "clock":
                    first["extension"][2] = 0
                elif name == "third":
                    second["extension"] = [True, True, 1]
                else:
                    c["audit"][3][5][0][0] = "B"
                f.validate_case("routes", c, self.subjects["routes"])

    def test_observer_fields_and_nested_clocks_without_window(self):
        c = deepcopy(self.cases["logbook"])
        step = c["launches"][0][0]
        counters = step["validation"]
        self.assertNotIn("window_bytes", counters)
        self.assertGreater(sum(v for k, v in counters.items() if k.endswith("_ns")), step["guard"])
        f.validate_case("logbook", c, self.subjects["logbook"])
        for field in counters:
            for value in (None, -1, True, 0.5):
                step["validation"] = counters.copy()
                if value is None:
                    del step["validation"][field]
                else:
                    step["validation"][field] = value
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    f.validate_case("logbook", c, self.subjects["logbook"])
        reads = counters["bind_ns"] + counters["external_ns"]
        for field, value in (("compare_ns", counters["external_ns"]+1),
                             ("hash_ns", reads-counters["compare_ns"]+1),
                             ("compare_ns", 0), ("hash_ns", 0),
                             ("compared_bytes", 2*counters["retained_bytes"]+1),
                             ("events_ns", step["guard"]), ("directory_ns", step["guard"]),
                             ("external_ns", step["guard"]), ("bind_ns", step["guard"]),
                             ("preflight_ns", step["guard"]), ("reap_ns", step["guard"])):
            step["validation"] = {**counters, field: value}
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                f.validate_case("logbook", c, self.subjects["logbook"])

    def test_blocks_and_receipts(self):
        for name in ("pdf", "paths", "pass", "repeat", "cpu", "order", "state", "fixed", "close"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                g = deepcopy(self.main["groups"][0])
                b = g["blocks"][0]
                rows = b["steps"][0]
                fixed = next(i for i, r in enumerate(rows) if r[0] == "ABfixed25")
                process = next(i for i, r in enumerate(rows) if r[0] == "bulk")
                if name == "pdf":
                    g["rounds"][0][2] = g["rounds"][len(rows)][2]
                elif name == "paths":
                    rows[process][9][1] = "I"
                elif name == "pass":
                    g["rounds"][0][0].pop()
                elif name == "repeat":
                    rows[0][7] += 1
                elif name == "cpu":
                    g["usage"][0][0][0] = 10**14
                elif name == "order":
                    rows.reverse()
                elif name == "state":
                    rows[fixed][5] = 0
                elif name == "fixed":
                    g["rounds"][fixed][1][0][15] = [False, True, 1]
                else:
                    b["costs"][self.header["arms"].index("ABauto25")][1] = 0
                f.validate_group(g, self.cases[g["id"]], self.header)
