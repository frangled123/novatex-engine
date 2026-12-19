# SPDX-License-Identifier: GPL-2.0-or-later
from copy import deepcopy
import unittest

from tools import results25 as r


class Receipts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan, cls.cases = r.study.inputs()
        cls.data = r.read(r.study.source.DATA/"baseline25.json", "baseline")

    def check_bad(self, data):
        with self.assertRaises(ValueError):
            r.validate(data, "baseline", self.plan, self.cases)

    def test_every_pass_is_stateless(self):
        rows = [s for g in self.data["groups"] for s in g["rounds"]]
        self.assertEqual(len(rows), 68*6*2*4)
        self.assertEqual(sum(len(r[0]) for r in rows), 4716)
        self.assertEqual({tag for row in rows for tag, _ in row[1]}, {"exec"})
        for project in r.pairs(self.data).values():
            self.assertEqual(set(project), set(self.plan["baseline"]))
            self.assertTrue(all(len(block) == 2 and min(block) > 0 for block in project.values()))

    def test_no_mixing(self):
        for key in ("current", "previous", "stock"):
            self.check_bad(dict(self.data, builds=self.data["builds"] | {key: "0"*64}))
        self.check_bad(dict(self.data, switches=self.data["switches"] | {"NL": {}}))
        self.check_bad(dict(self.data, groups=self.data["groups"][1:]))

    def test_swapped_or_invented_work(self):
        first, *rest = self.data["groups"]
        for name in ("pdf", "pass", "cpu", "order", "revision", "state", "load", "repeat"):
            g = deepcopy(first)
            row = g["blocks"][0]["steps"][0][0]
            if name == "pdf":
                g["rounds"][0][2] = g["rounds"][6][2]
            elif name == "pass":
                g["rounds"][0][0].pop()
            elif name == "cpu":
                g["usage"][0][0][0] = g["rounds"][0][0][0]
            elif name == "order":
                g["blocks"][1]["steps"][0].reverse()
            elif name == "revision":
                g["references"][0][0] = g["references"][1][0]
            elif name == "state":
                row[5] = 1024
            elif name == "load":
                g["usage"][0][0][1] = False
            else:
                row[7] += 1
            with self.subTest(name=name):
                self.check_bad(dict(self.data, groups=[g, *rest]))
