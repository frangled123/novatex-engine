# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the production Rust object with the same C declarations as the engine."""

import shutil
import sys
import unittest

from tools import build_v2_abi as abi


class NativeABI(unittest.TestCase):
    @unittest.skipUnless(shutil.which("rustc"), "Rust toolchain not installed")
    def test_v2_native_bulk_abi(self):
        triple = abi.host()
        if sys.platform == "win32" and triple not in abi.MSVC:
            self.skipTest("Native V2 ABI needs MSVC Rust on Windows")
        self.assertEqual(abi.check(triple), "V2 ABI run 160 820 1264")
