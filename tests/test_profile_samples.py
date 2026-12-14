# SPDX-License-Identifier: GPL-2.0-or-later
"""Check that a flat sampled profile cannot be mistaken for a call trace."""

import unittest

from tools import profile_samples


class FlatSamples(unittest.TestCase):
    def test_sample_counts_and_function_names(self):
        sample = """Flat profile:

Each sample counts as 0.01 seconds.
  %   cumulative   self              self     total
 time   seconds   seconds    calls   s/call   s/call  name
 75.00      0.03     0.03                             scan_line
 25.00      0.04     0.01                             helper(int, int)
  0.00      0.04     0.00                             unused
"""
        result = profile_samples.parse(sample)
        self.assertEqual(result["samples"], 4)
        self.assertEqual(result["period_s"], 0.01)
        self.assertEqual([(f["function"], f["samples"]) for f in result["functions"]],
                         [("scan_line", 3), ("helper(int, int)", 1)])

    def test_empty_profiles_have_no_result(self):
        for text in ("", "Each sample counts as 0 seconds.",
                     "Each sample counts as 0.01 seconds.\n 0.00 0.00 0.00 idle"):
            with self.assertRaises(RuntimeError):
                profile_samples.parse(text)
