# SPDX-License-Identifier: GPL-2.0-or-later
import struct
import unittest
from unittest.mock import patch

from tools import build_boot as build, boot_cost, verify_boot


class BootstrapTests(unittest.TestCase):
    def test_all_four_consumers_and_separate_modules(self):
        for counts in (b"3 4 489056 7 1334394 0", b"2 0 0 7 1334394 0", b"1 4 489056 0 0 0"):
            self.assertEqual(verify_boot.decode(b"NVBOOT "+counts), list(map(int, counts.split()[:-1])))
        for line in (b"", b"NVBOOT 3 3 489056 7 1334394 0", b"NVBOOT 2 0 0 7 1334394 1",
                     b"NVBOOT 1 4 489056 7 1334394 0", b"NVBOOT 3 4 489056 7 1334394 0\n"*2):
            with self.assertRaises(ValueError):
                verify_boot.decode(line)
        with self.assertRaises(ValueError):
            boot_cost.standalone("untrusted")

    def test_packet_has_no_pointers_or_dynamic_captures(self):
        def rule(pos=0, kind=5, size=2, capacity=32):
            return struct.pack("<4I", 1, 1, 1, capacity) + b"xcode" + struct.pack("<IHBB", pos, 0, kind, size)
        with self.assertRaises(ValueError):
            build.tables(rule()*4, bytearray())
        with patch.object(build, "UCD", build.digest(b"x")):
            for bad in (None, rule(pos=1), rule(kind=13), rule(kind=0), rule(size=0), rule(capacity=38)):
                packet = (bad or rule()) + rule()*3
                with patch.object(build, "TABLES", build.digest(packet)):
                    if bad is None:
                        self.assertEqual(len(build.tables(packet, bytearray())), 4)
                    else:
                        with self.assertRaises(ValueError):
                            build.tables(packet, bytearray())

    def test_malformed_dump_header_cannot_enter_engine(self):
        header = b"\x1bLua\x53\0"+bytes(6)+bytes((4, 8, 4, 8, 8))+bytes(17)+b"\x04@NVx"
        with patch.object(build.subprocess, "check_output", return_value=header):
            self.assertEqual(build.prototype("compiler", b"local x"), header)
        for packet in (header.replace(b"@NV", b"@NG"), header[:-1], header.replace(b"\x53", b"\x54")):
            with patch.object(build.subprocess, "check_output", return_value=packet):
                with self.assertRaises(ValueError):
                    build.prototype("compiler", b"local x")
