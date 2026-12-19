# SPDX-License-Identifier: GPL-2.0-or-later
import unittest

from tools.verify_fused24 import decode


class FusedTests(unittest.TestCase):
    def test_no_binding_without_consumption(self):
        self.assertEqual(decode(b"NVFUSED 1 2 8 3 4 2"), [1, 2, 8, 3, 4, 2])
        for raw in [b"", b"NVFUSED 1 2 1 3 4 2", b"NVFUSED 1 2 19 3 4 2",
                    b"NVFUSED 1 2 8 0 4 2", b"NVFUSED 1 2 8 3 4 500"]:
            with self.assertRaises(ValueError):
                decode(raw)
