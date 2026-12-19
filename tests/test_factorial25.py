# SPDX-License-Identifier: GPL-2.0-or-later
import unittest

from tools import factorial25 as f


class Factorial(unittest.TestCase):
    def test_fixed_l_and_orthogonal_switches(self):
        self.assertEqual(set(f.results.study.inputs()[0]["factors"]), {"stock", *f.CELLS})
        for name, (n, u, macro) in f.CELLS.items():
            flags = f.results.study.flags(name)
            expected = {"NOVATEX_BOOT", "NOVATEX_LAYOUT" if n else "NOVATEX_INFLATE"}
            if u:
                expected.add("NOVATEX_UNICODE")
            if macro:
                expected.add("NOVATEX_FUSED")
            self.assertEqual(flags, dict.fromkeys(expected, "1"))

    def test_sign_units_and_interactions(self):
        x = {k: 100+2*n-3*u+5*m+8*n*u+12*u*m-20*n*u*m for k, (n, u, m) in f.CELLS.items()}
        self.assertEqual({term: f.effect(x, term) for term in f.TERMS},
                         dict(N=1, U=2, F=6, NU=-2, NF=-10, UF=2, NUF=-20))
        x.pop("ZLUF")
        with self.assertRaises(ValueError):
            f.effect(x, "NUF")

    def test_four_blocks_have_separate_results(self):
        inputs = [f.results.read(f.results.study.source.DATA/(key+"25.json"), key)
                  for key in ("factors", "repeat")]
        with self.assertRaises(ValueError):
            f.reduce_pairs(inputs[0], inputs[0])
        subjects = set()
        for data in inputs:
            for g in data["groups"]:
                a, b = f.sessions(g, data["arms"])
                subjects.add(g["id"])
                for name in f.CELLS:
                    self.assertEqual(a[name]["order"] + b[name]["order"], 10)
                    for row in [a[name], b[name]]:
                        self.assertAlmostEqual(row["cpu_first"]+row["cpu_reruns"], row["cpu"])
                        self.assertAlmostEqual(row["host"]+row["first_pass"]+row["reruns"], row["wall"])
        self.assertEqual(len(subjects), 9)
