# SPDX-License-Identifier: GPL-2.0-or-later
import unittest

from tools import verify_unicode24


class UnicodeTests(unittest.TestCase):
    def test_conversion_receipt_requires_both_paths_once(self):
        good = b"NVUNICODE 915 143\n"
        self.assertEqual(verify_unicode24.conversions(good), [915, 143])
        for row in (good*2, b"", b"NVUNICODE 0 50", b"NVUNICODE 5 0", b"NVUNICODE 1 1 1"):
            with self.assertRaises(ValueError):
                verify_unicode24.conversions(row)
