# SPDX-License-Identifier: GPL-2.0-or-later
import unittest

from tools import build_arena as build, verify_arena as audit, verify_inflate


class ArenaTests(unittest.TestCase):
    def test_arena_rejects_detached_or_lost_accounting(self):
        values = dict.fromkeys(audit.COUNTS, 0)
        values.update(calls=10, guarded=2, simple=3, templated=5, attempted=23, reads=22, contiguous=17,
                      scan_take=3, main_take=17, substitutions=2, parameters=4,
                      capacity=40, peak=7, published=17, reclaimed=16, live_slots=1,
                      recycled=48, copies=60, interior=24, probed=35, linear=19)

        def line(**changed):
            fields = " ".join(f"{k}={v}" for k, v in (values | changed).items())
            return b"NVSPAN 22 10\nNVARENA "+fields.encode()

        self.assertEqual(audit.decode(line()), values)
        for bad in (line(guarded=4), line(reclaimed=17), line(live_slots=0), line(peak=42),
                    line(recycled=61), line(reads=25), line(contiguous=23), line(linear=25),
                    line(parameters=1), line(main_take=18), line(extra=1), line()+b"\n"+line()):
            with self.assertRaises(ValueError):
                audit.decode(bad)

    def test_arena_no_fetch_or_writer_switches(self):
        words = """#include "ptexlib.h"
    register halfword t = token_info(iloc);
    token_info(q) = v;
        if (!get_next_file())"""
        text = build.hooks("tex/textoken.c", words, False)
        self.assertIn("project_bootstrap()", text)
        self.assertIn("token_info(q) = v;", text)
        for item in ("cp_reverse", "nv_live", "NV_INC", "cp_edit", "ft_next"):
            self.assertNotIn(item, text)
        with self.assertRaises(ValueError):
            build.hooks("tex/textoken.c", words+words, True)

    def test_format_rejects_missing_or_impossible_consumption(self):
        good = b"NVINFLATE 41 103 8 80"
        self.assertEqual(verify_inflate.decode(good), [41, 103, 8, 80])
        for invalid in (b"", b"NVINFLATE 41 103 0 80", b"NVINFLATE 41 103 8 104",
                        b"NVINFLATE 41 103 104 90", good+b"\n"+good,
                        good+b"\nNovaTeX format fallback unsupported-mode"):
            with self.assertRaises(ValueError):
                verify_inflate.decode(invalid)
