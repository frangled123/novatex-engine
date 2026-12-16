# SPDX-License-Identifier: GPL-2.0-or-later
from collections import Counter
import unittest

from tools import review_math, review_profile as profile, review_tenkana as review


class ReviewTests(unittest.TestCase):
    def test_block_positions_and_neighbours(self):
        orders = [review.order(i) for i in range(3, 33)]
        for position in zip(*orders):
            self.assertEqual(Counter(position), Counter({mode: 6 for mode in review.MODES}))
        adjacent = Counter(pair for row in orders for pair in zip(row, row[1:]))
        self.assertEqual(adjacent, Counter({(a, b): 6 for a in review.MODES for b in review.MODES if a != b}))

    def test_edit_uses_first_pass(self):
        cold = ("tenkana: pass 1 (full run, 2.4s).\n"
                "tenkana: pass 2 (resumed from the preamble snapshot, 0.4s).")
        self.assertEqual(review.trace(cold)["decision"], "full")
        edit = "tenkana: pass 1 (resumed at line 156 of ch3.tex, 1.2s)."
        self.assertEqual(review.trace(edit)["events"], ["line"])
        same = "tenkana: nothing changed; the output is up to date."
        self.assertEqual(review.trace(same)["passes"], 0)
        for invalid in ("", cold + "\n" + same, cold + "\ntenkana: references still changing",
                        cold.replace("pass 2", "pass 3"), edit.replace("156", "0"),
                        edit.replace("resumed", "unknown")):
            with self.assertRaises(RuntimeError):
                review.trace(invalid)

    def test_complete_screen_requires_real_edit_hit(self):
        expected = [(label, review.identify(files)["revision"]) for label, files in review.history("book", 1)]
        rows = []
        for label, revision in expected:
            modes = (*review.MODES, "strict") if label == "restore" else review.MODES
            builds = {k: {"events": ["preamble"]} for k in modes}
            rows.append(dict(label=label, revision=revision, builds=builds,
                             differences={k: [] for k in modes if k != "clean"}))
        screen = dict(case="book", plan=review.digest(expected), rows=rows, checked=True, pairs=False,
                      tool="pinned", host={}, reference="ref", fmt="format", preview="cli",
                      candidate="candidate", optimization="O2", probe={}, readers={}, upstream="upstream")
        self.assertTrue(review.eligible(screen, screen))
        for change in (dict(checked=False), dict(tool="other"), dict(rows=rows[:-1]), dict(pairs=True)):
            self.assertFalse(review.eligible({**screen, **change}, screen))
        rows[1]["builds"]["snap"]["events"] = ["full", "preamble"]
        self.assertFalse(review.eligible(screen, screen))
        rows[1]["builds"]["snap"]["events"] = ["line"]
        rows[-1]["differences"]["strict"].append("p1 mapping")
        self.assertFalse(review.eligible(screen, screen))

    def test_tail_and_inline_are_distinct(self):
        for case, label, count in (("book", "tail", 30), ("echo", "main", 30), ("echo", "external", 30)):
            rows = list(review.history(case, 30))
            ids = {review.identify(s)["revision"] for name, s in rows if name == label}
            self.assertEqual(len(ids), count)
            self.assertEqual(rows[0][1], rows[-1][1])

    def test_exclusive_times_do_not_add_preamble_or_reruns(self):
        functions = {k: dict(self_ns=1000000, first_ns=1000000)
                     for k in review.bench.measurements.PROFILE_FUNCTIONS}
        trace = dict(functions=functions, document_ns=10000000, elapsed_ns=15000000)
        row = dict(ms=34, passes_ms=[16, 18], processes=[dict(profile=trace)]*2)
        report = profile.breakdown(row)
        self.assertAlmostEqual(sum(report["fraction"].values()), 1)
        self.assertEqual(report["preamble_ms"], 18)
        self.assertEqual(report["rerun_ms"], 18)
        self.assertEqual(report["exclusive_ms"]["outside"], 4)
        with self.assertRaises(RuntimeError):
            profile.breakdown(dict(row, ms=29))

    def test_diagnostics_leave_math_content_alone(self):
        variants = dict(review_math.variants())
        self.assertEqual(variants["reference"], review_math.check_startup.MIXED)
        self.assertEqual(len({s.split(br"\begin{document}")[1] for s in variants.values()}), 1)
        self.assertIn(b"lum-xits", variants["lum"])
        _, files = next(review.history("echo", 1))
        copy = profile.instrument(files)
        self.assertIn(b"novaprobe", copy["main.tex"])
        self.assertNotIn(b"novaprobe", files["main.tex"])
