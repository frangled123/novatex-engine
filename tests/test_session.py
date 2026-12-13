# SPDX-License-Identifier: GPL-2.0-or-later
"""The native job also exercises the real worker and a forced full rebuild."""

import unittest

from tools import bench_session as replay


class SessionControls(unittest.TestCase):
    def test_fixed_revisions_and_undo(self):
        seed = replay.original()
        current = seed
        revisions = {replay.bench_edits.identify(seed)["revision"]}
        for step, (name, _, _) in replay.CHANGES.items():
            changed = replay.edit(current, step)
            self.assertEqual([key for key in current if changed[key] != current[key]], [name])
            self.assertEqual(replay.edit(changed, step), current)
            current = changed
            revisions.add(replay.bench_edits.identify(current)["revision"])
        self.assertEqual(len(revisions), 5)
        self.assertEqual(replay.original(), seed)

    def test_reject_stale_pdf_on_each_edit_and_reference_errors(self):
        original = replay.original()
        aux = br"\newlabel{ledger}{{1}{2}{}{section.1}{}}"
        first = "Morning at Otter Bend seven sandpipers The evening ledger is on page 2."
        last = "Evening ledger Otter Bend five herons"
        pages = [{"words": text.split()} for text in (first, last)]
        replay.check_content(pages, aux, original)
        for step in replay.CHANGES:
            with self.subTest(step=step), self.assertRaisesRegex(RuntimeError, "stale"):
                replay.check_content(pages, aux, replay.edit(original, step))
        for incorrect in (aux.replace(b"{2}", b"{1}"), aux + aux, b""):
            with self.assertRaisesRegex(RuntimeError, "ledger"):
                replay.check_content(pages, incorrect, original)
        pages[0]["words"][-1] = "1."
        with self.assertRaisesRegex(RuntimeError, "reference"):
            replay.check_content(pages, aux, original)

    def test_fallback_does_not_count_as_hit_or_enter_ratio(self):
        sample = dict(step="last", builds=dict(retained={"ms": 400}, clean={"ms": 800},
                                             session=dict(ms=200, decision="hit")))
        miss = dict(step="last", builds={"session": dict(ms=995, decision="fallback")})
        small = replay.summarize([sample] * 29 + [miss])
        self.assertNotIn("paired_retained_over_session", small["steps"]["last"])
        report = replay.summarize([sample] * 30 + [miss])
        self.assertEqual((report["hits"], report["fallbacks"]), (30, 1))
        self.assertEqual(report["fallback"]["p50_ms"], 995)
        self.assertEqual(report["steps"]["last"]["paired_retained_over_session"]["ci95"], [2, 2])
        self.assertEqual(report["steps"]["last"]["retained_minus_session"]["n"], 30)

    def test_six_orders_balance_positions(self):
        for mode in ("session", "retained", "clean"):
            self.assertEqual(sorted(order.index(mode) for order in replay.ORDERS),
                             [0, 0, 1, 1, 2, 2])
