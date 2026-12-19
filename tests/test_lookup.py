# SPDX-License-Identifier: GPL-2.0-or-later
import unittest

from tools import lookup_trials as trial


class Lookup(unittest.TestCase):
    def test_order_and_intervention(self):
        study = trial.study
        f = study.f
        cases = f.read(f.DATA/"round25/audit25.json", "audit", False)["cases"]
        for key, subjects in trial.SETS.items():
            data = f.study.source.read(f.DATA/"round28"/(key+".json"), trial.PINS[key])
            info = study.header(key, trial.DIRECT, trial.BINARY)
            study.check(data, key, cases, info, subjects)
            data["switches"]["lookup"] = data["switches"]["withdraw"]
            with self.assertRaises(ValueError):
                study.check(data, key, cases, info, subjects)

    def test_same_glyph_stream_and_every_slot_checked(self):
        source = trial.study.f.study.source
        folder = source.DATA/"round28"
        audit = source.read(folder/"audit.json", "7651a76dbda1f5306ab348fb9e255a6dcb02937eac50e2368f453f3fda82b963")
        plain = source.read(folder/"ordinary.json", "42cbcfc66d8d186da693166179ae90d8a8ae3fe344ababda646dde8268c08419")
        self.assertTrue(audit["complete"] and plain["complete"])
        self.assertEqual(audit["stock"], plain["stock"])
        self.assertNotEqual(audit["binary"], plain["binary"])
        self.assertEqual(plain["binary"], trial.BINARY)
        self.assertEqual(set(audit["vm"]), {"ordinary", "sanitized"})
        for counts in audit["vm"].values():
            self.assertEqual(len(counts), 8)
            self.assertGreater(min(counts), 0)
        self.assertEqual(len(audit["rows"]), 8)
        self.assertEqual([r[1] for r in audit["rows"][:3]], ["1", "0", "invalid"])
        for left, right in zip(audit["rows"], plain["rows"], strict=True):
            self.assertEqual(left[:2], right[:2])
            self.assertEqual(left[4], right[4])
            if left[0] == "shape":
                self.assertEqual(left[4], [41, 56])
            self.assertTrue(left[-1])
            self.assertEqual(right[-1], [None]*len(left[-1]))
            for counts in left[-1]:
                if left[1] == "1":
                    self.assertEqual(len(counts), 8)
                    self.assertGreater(min(counts), 0)
                else:
                    self.assertIsNone(counts)

    def test_reject_missing_or_ambiguous_counter(self):
        decode = trial.verify.decode
        ok = b"NVLOOKUP 50 1 0 1 1 1 1 9\n"
        self.assertEqual(decode(ok)[0], 50)
        for invalid in (b"", ok+ok, ok[:-2], ok.replace(b"50", b"-1")):
            with self.assertRaises(ValueError):
                decode(invalid)
