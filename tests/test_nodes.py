# SPDX-License-Identifier: GPL-2.0-or-later
"""Check the oracle separately from the LuaHBTeX experiment."""

import unittest

from tools import bench_experiment, check_nodes as nodes


LINE = "L 31 0 TLT 1 0 0x1.1p+0 "
TRACE = "\n".join([
    "P 1 13", LINE + "A201 G65/2 K-1 G86/2",
    "P 2 23", LINE + "A202 G65/2 K1441793 S0/0/0", LINE + "G86/2",
    "P 3 33 D1 D3", LINE + "A203 G45/2 disc/1 S0/0/0", LINE + "G45/2 disc/3 S0/0/0",
    "P 4 43", LINE + "A204 G27700/1 G233/2 R+TRT G57/3 R-TRT K8090 R+TLT G51/3 R-TLT",
])


class NodeChecks(unittest.TestCase):
    def test_requires_real_controls(self):
        self.assertEqual(nodes.trace_rows(TRACE), [1, 2, 2, 1])
        for event in ("P 1 13", "A203", "K1441793", "disc/3", "disc/1",
                      "G27700/", "R+TRT", "K8090", "0x1.1p+0"):
            with self.subTest(event=event), self.assertRaises(RuntimeError):
                nodes.trace_rows(TRACE.replace(event, ""))

    def test_keep_exact_node_number_rounding_and_width(self):
        nodes.compare_trace(TRACE, TRACE)
        for a, b in (("P 1 13", "P 1 19"), ("0x1.1", "0x1.10001"),
                     ("G86/2", "G86/3"), ("K-1", "K-2"), ("G57", "G58"), ("TLT", "TRT")):
            with self.subTest(event=a), self.assertRaises(RuntimeError):
                nodes.compare_trace(TRACE, TRACE.replace(a, b))
        with self.assertRaises(RuntimeError):
            nodes.compare_trace(TRACE, TRACE[:-1])

    def test_reject_inconsistent_or_absent_measurements(self):
        def check(counts, case="survey"):
            row = dict(passes=1, processes=[dict(tool="engine",
                       experiments=["NOVATEX_NODES_V1 " + counts])])
            bench_experiment.check_sample("nodes", row, True, case)

        check("2 3 768 767 5 1 301")
        check("0 0 0 0 0 0 0", "table")
        for counts in ("0 0 0 0 0 0 0", "1 1 257 257 0 0 10", "2 1 5 5 0 0 20",
                       "1 1 2 3 0 0 4", "1 1 5 5 0 1 23", "1 1 5 5 0 0 0"):
            with self.assertRaises(RuntimeError):
                check(counts)
