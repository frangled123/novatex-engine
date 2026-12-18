# SPDX-License-Identifier: GPL-2.0-or-later
import unittest

from tools import build_frames as build, verify_frames as audit


class FrameTests(unittest.TestCase):
    def test_frame_report_balances_real_work(self):
        values = dict.fromkeys(audit.COUNTS, 0)
        values.update(calls=6, arguments=4, cold=1, reuse=2, install=2, rejected=1, guarded=1,
                      requests=12, hits=7, barriers=5, retire=1)
        span = b"NVSPAN 7 6 2 9 12 1 1\n"

        def line(**updates):
            return span + b"NVFRAME " + " ".join(
                f"{k}={v}" for k, v in (values | updates).items()).encode()

        self.assertEqual(audit.decode(line())["loaded"], 9)
        for bad in (line(install=3), line(hits=6), line(barriers=0), line(rejected=2), line(extra=0),
                    line(arguments=8), line(copies=-1), line()+b"\n"+line()):
            with self.assertRaises(ValueError):
                audit.decode(bad)
        with self.assertRaises(ValueError):
            audit.decode(line(), observe=True)

    def test_frame_barrier_guards_recycled_token_numbers(self):
        body = build.hooks("tex/align.c", '#include "ptexlib.h"\ntoken_link(q) = 0;', False)
        self.assertIn("cp_link(q) = 0;", body)
        self.assertIn("uint16_t *cp_reverse", body)
        self.assertIn("cp_span_write(cp_reverse, pos)", body)
        self.assertIn("cp_edit(a)->hhlh", body)
        self.assertIn("cp_edit(a)->hhrh", body)
        self.assertNotIn("cp_run_write", body)

    def test_group_splice_keeps_consumption_and_free_list_accounted(self):
        baseline = dict.fromkeys(audit.COUNTS, 0)
        baseline.update(scanned=14, list_reads=12, allocations=13, released=11, copies=8)
        splice = baseline | dict(template_hits=1, groups=2, shared=1, hits=4, list_reads=8,
                                 allocations=9, released=7, copies=4)
        arms = {"observe": [baseline], "FS": [splice]}
        audit.check_work(arms)
        for field in ("scanned", "list_reads", "allocations", "released", "copies", "hits"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                audit.check_work(arms | {"FS": [splice | {field: splice[field]+1}]})
        with self.assertRaises(ValueError):
            audit.check_work(arms | {"F": [splice]})
        with self.assertRaises(ValueError):
            audit.check_work(arms | {"FS": []})
        with self.assertRaises(ValueError):
            audit.check_work(arms | {"F": [baseline | {"template_hits": 1}]})

    def test_dispatch_cannot_skip_a_placeholder_or_executable(self):
        before = dict.fromkeys(audit.COUNTS, 0)
        before.update(calls=4, expansion=8, execution=2, list_reads=11, scanned=3, parameter_frames=2)
        after = before | dict(list_reads=3, hits=8, direct=7, substitute=2, scan_direct=1,
                              simple=1, delivered=2, main_direct=1)
        audit.check_work({"observe": [before], "FD": [after]})
        for k in ("parameter_frames", "execution", "calls", "scanned", "expansion", "main_direct"):
            with self.subTest(field=k), self.assertRaises(ValueError):
                audit.check_work({"observe": [before], "FD": [after | {k: 0}]})
        with self.assertRaises(ValueError):
            audit.check_work({"observe": [before], "F": [after]})
