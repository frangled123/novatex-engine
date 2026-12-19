# SPDX-License-Identifier: GPL-2.0-or-later
import io
import sys
import unittest
from unittest.mock import patch


class WindowTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "linux", "Linux checkpoint profile")
    def test_complete_equality_across_short_reads_and_reuse(self):
        from tools import preview_engine as engine

        class Short(io.BytesIO):
            def readinto(self, b):
                return super().readinto(b[:71])

        window = engine.Window()
        self.addCleanup(window.close)
        width = engine.WINDOW
        data = b"x"*(2*width)+b"!"
        for n in (0, 1, width-1, width, width+1, width*2, len(data)):
            current = data[:n]
            for stream in (io.BytesIO, Short):
                self.assertTrue(window.compare(stream(current), current))
                self.assertFalse(window.compare(stream(current+b"x"), current))
                if n:
                    self.assertFalse(window.compare(stream(current[:-1]), current))
                    self.assertFalse(window.compare(stream(current[:-1]+b"y"), current))
        self.assertEqual(len(window.scratch), width)
        self.assertGreater(window.stats["window_bytes"], 0)
        window.close()
        self.assertIsNone(window.scratch)

    @unittest.skipUnless(sys.platform == "linux", "Linux checkpoint profile")
    def test_engine_manifest_alone_cannot_authorize_a_profile(self):
        from tools import preview_engine as engine
        record = dict(binary=engine.BINARY, erased=engine.STOCK, ledger=engine.LEDGER, audit=False)
        with patch.object(engine.verify25.build, "verify", return_value=record) as check:
            self.assertEqual(record, engine.verify(None, None))
            for key in record:
                check.return_value = dict(record, **{key: True})
                with self.assertRaises(ValueError):
                    engine.verify(None, None)
