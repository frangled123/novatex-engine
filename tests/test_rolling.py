# SPDX-License-Identifier: GPL-2.0-or-later
import unittest
from unittest.mock import Mock, patch

from tools import check_rolling as checks, rolling


class Rearm(unittest.TestCase):
    def test_wrong_link_even_when_outline_and_link_agree(self):
        guide = dict(page=1, mode="/XYZ")
        sample = dict(page=21, mode="/XYZ")
        row = dict(bookmarks=[dict(title="Guide", target=guide), dict(title="Scale reading", target=sample)],
                   pages=[dict(links=[dict(target=sample)]), dict(links=[dict(target=guide)])])
        checks.destinations(row, 21)
        with self.assertRaisesRegex(ValueError, "bookmark"):
            checks.destinations(row, 22)
        row["pages"][1]["links"][0]["target"] = sample
        with self.assertRaisesRegex(ValueError, "link"):
            checks.destinations(row, 21)

    def test_reuse_rejects_old_parent_after_invalidation(self):
        first = dict(step="seed", revision="A", prepare=dict(decision="ready", epoch=1, revision="A"),
                     builds=dict(session=dict(decision="first", pages=[])))
        swap = dict(step="reorder", revision="B", prepare=dict(decision="ready", epoch=2, revision="B"),
                    builds=dict(session=dict(decision="fallback", reason="input-order-changed",
                                             epoch=1, prepared_from="A", pages=[])))
        hit = dict(step="leaf", revision="C", changed=["new.tex"],
                   builds=dict(session=dict(decision="hit", epoch=2, prepared_from="B")))
        checks.verify("tree", [first, swap, hit], True)
        for epoch, revision in ((1, "B"), (2, "A"), (1, "A")):
            hit["builds"]["session"].update(epoch=epoch, prepared_from=revision)
            with self.assertRaisesRegex(ValueError, "Old parent"):
                checks.verify("tree", [first, swap, hit], True)

    def test_effect_and_wrong_prefix_retire_worker(self):
        state = rolling.Rolling(None, {}, "manager", history=True)
        state.identity = "A"
        worker = state.worker = Mock()
        edits = dict(checks.revisions("runoff", 1))
        for label, files in edits.items():
            self.assertEqual(rolling.admission(files, True), label != "write")
        row = {}
        with patch.object(rolling.c, "full") as full:
            state.compile(edits["write"], None, row)
            worker.close.assert_called_once()
            worker.replay.assert_not_called()
            full.assert_called_once()
        self.assertEqual(row["reason"], "prefix-or-effects")
        self.assertIsNone(state.worker)
        for key, target, replacement in (("main.tex", b"20", b"16"), ("body.tex", b"12", b"1234"),
                                         ("body.tex", b"12", b"^^41"), ("body.tex", b"guide", b"bogus")):
            files = rolling.ledger()
            self.assertIn(target, files[key])
            files[key] = files[key].replace(target, replacement)
            self.assertFalse(rolling.admission(files, True))

    def test_no_hit_assigned_to_disabled_or_failed_request(self):
        state = rolling.Rolling(None, {}, None)
        row = {}
        with patch.object(rolling.c, "full", side_effect=RuntimeError("error in chapter")):
            with self.assertRaises(RuntimeError):
                state.compile({}, None, row)
        self.assertEqual(row, dict(decision="fallback", reason="disabled"))
        self.assertIsNone(state.worker)

    def test_include_first_rearm_and_discarded_work(self):
        def entry():
            return dict(builds={k: dict(ready_ms=1, verified_ms=2, checked_ms=4, total_ms=4, passes=2)
                                for k in rolling.ROLES}, wall_until_publish_ms=8, wall_total_ms=9)
        initial, edit = entry(), entry()
        initial["builds"]["session"].update(total_ms=9)
        initial["prepare"] = dict(passes=1, start=dict(parent_peak_rss_kib=9, manager_peak_rss_kib=8))
        edit["builds"]["session"].update(decision="fallback", reason="rerun-required", rejected_passes=1)
        stats = checks.summarize([initial, edit])
        self.assertEqual(stats["totals_ms"]["session"], 13)
        self.assertEqual([stats["passes"][k] for k in ("session", "rejected", "prepare")], [4, 1, 1])
        self.assertIsNone(stats["total_ms"]["session"]["p95_ms"])
        self.assertIsNone(stats["total_ms"]["retained_over_session"])
