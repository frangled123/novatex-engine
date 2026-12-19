# SPDX-License-Identifier: GPL-2.0-or-later
import struct
import unittest

from tools import build_native24 as build, verify_native24 as verify


class NativeLayoutTests(unittest.TestCase):
    def test_unaligned_native_stream_including_twelve_byte_words(self):
        trace = struct.pack("<8I", 0x1000001, 0x4000002, 0x8000001, 0xc000001, 1, 2, 1, 1)
        data = bytes(range(37))
        native = build.transcode(data, trace)
        self.assertEqual(native, data[:1]+b"".join(data[i:i+4][::-1] for i in (1, 5, 9, 13))
                         +data[17:25][::-1]+data[25:][::-1])
        self.assertEqual(build.transcode(native, trace), data)

    def test_reject_missing_trailing_and_unbounded_data(self):
        for key, times in [(0, 1), (0x4000001, 0), (0x4000000, 1), (0x2000002, 1),
                           (0x4ffffff, 0xffffffff), (0x1000003, 1), (0x4000001, 2)]:
            with self.subTest(key=key, times=times), self.assertRaises(ValueError):
                build.transcode(b"test", struct.pack("<II", key, times))
        for trace in (b"", b"x"*7, b"x"*9):
            with self.assertRaises(ValueError):
                build.transcode(b"", trace)

    def test_missing_double_or_partial_load_is_not_evidence(self):
        line = b"NVLAYOUT 15385854 243547 10 20\n"
        self.assertEqual(verify.layout_record(line)[1:], [243547, 10, 20])
        for data in (b"", line*2, line.replace(b"854", b"852"), line.replace(b"10", b"0")):
            with self.assertRaises(ValueError):
                verify.layout_record(data)
