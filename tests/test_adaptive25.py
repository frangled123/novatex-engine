# SPDX-License-Identifier: GPL-2.0-or-later
import unittest
from unittest.mock import patch

from tools import adaptive25 as a, holdouts25, measure25


def key(revision="source", stamp=0, data=b"active"):
    return ("root", 1, ("engine",), {}, [], revision, "cache",
            {".fls": (1, 2, len(data), stamp, stamp, data)}, {"engine": 12})


class Extension(unittest.TestCase):
    def test_actual_lifetime_and_transitions(self):
        src = holdouts25.source
        report = src.read(src.DATA/"controls25.json",
                          "2a968f006a4b18a401aee7c8dc9797133292b4707f2b54eed5bf4897d21a4b63")
        for issue in ("corrupt", "stale", "cancel", "timeout", "crash", "diagnostic"):
            self.assertGreater(report[issue], 0)
        self.assertEqual(report["cache"], "cache-changed")
        self.assertEqual(report["recorder"], [0, "recorder-changed", 0, "recorder-lost"])
        self.assertEqual(report["font"]["combined"][-1]["samples"][0]["reason"], "font-changed")
        self.assertEqual([bool(r[2][0][1]) for r in report["transitions"]],
                         [False, True, False, False, False, True])
        self.assertEqual([r[2][0][2] for r in report["transitions"]][2:4], ["dynamic", "dynamic"])
        for key in ("lua-read", "writes", "appears", "shadow", "timestamp"):
            self.assertTrue(all(not r[2][0][1] for r in report[key][1:]))

    def test_exact_receipts_and_changed_inputs(self):
        self.assertTrue(a.equivalent(key(), key(stamp=2)))
        for new in (None, key("different"), key(data=b"staged"), key()[:-2]+({}, {}),
                    key()[:-1]+({"engine": 91},), ("other-project", *key()[1:])):
            self.assertFalse(a.equivalent(key(), new))

    def test_only_one_renewal_and_no_authority(self):
        runner = a.Bounded.__new__(a.Bounded)
        runner.hint, runner.audit = (17, key(), "clock-scan"), False
        runner.proc, runner.points, runner.observed = None, [], None

        def full(self, *args):
            self.hint = None
            return dict(candidate=True, choice="full", select_ns=1, guard=2, ns=3,
                        resume=0, saved=0), b"", 3

        with patch.object(a.old.Adaptive, "__call__", full), patch.object(
                a.old, "negative_key", return_value=key(stamp=1)) as check:
            first, _, _ = runner([], None, {}, "", {})
            self.assertEqual(first["extension"][:2], [False, True])
            self.assertIsNotNone(runner.hint)
            self.assertEqual(first["ns"], first["guard"]+1)
            second, _, _ = runner([], None, {}, "", {})
            self.assertEqual(second["extension"], [True, False, 0])
            self.assertIsNone(runner.hint)
            self.assertFalse(runner.points)
            check.assert_called_once()

    def test_failed_refresh_discards_hint(self):
        runner = a.Bounded.__new__(a.Bounded)
        runner.hint, runner.audit = (17, key(), "lua-rename"), False
        runner.proc, runner.points, runner.observed = None, [], None
        with patch.object(a.old.Adaptive, "__call__", side_effect=TimeoutError), patch.object(runner, "close"):
            with self.assertRaises(TimeoutError):
                runner([], None, {}, "", {})
        self.assertIsNone(runner.hint)
        self.assertFalse(runner.second)

    def test_registered_independent_material(self):
        data = holdouts25.registration()
        self.assertEqual(set(measure25.SETS["held"]), data["qualified"].keys())
        self.assertFalse(set(measure25.SETS["main"]) & data["qualified"].keys())
        self.assertEqual(len(data["stock"]), 31)
        self.assertEqual(sum(not r[0] for r in data["stock"].values()), 27)
        self.assertEqual(measure25.DIRECT["bulk"], dict(a.Bounded.native, NOVATEX_BOOT="1"))
        self.assertEqual(a.old.Adaptive.native, a.old.NATIVE)
        self.assertEqual(set(measure25.ARMS), set(measure25.schedule("main")))
