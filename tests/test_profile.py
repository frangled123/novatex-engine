# SPDX-License-Identifier: GPL-2.0-or-later
"""Deliberate corruption and accounting controls for the native timing wire format."""

import copy
import json
import unittest

from tools import measurements as m, profile_engine as profile


def record():
    functions = {k: dict(calls=0, first_ns=0, last_ns=0, inclusive_ns=0, self_ns=0)
                 for k in m.PROFILE_FUNCTIONS}
    for key, start, end in [("lua_initialize", 1, 10), ("load_fmt_file", 11, 20),
                            ("main_control", 25, 80), ("ship_out", 62, 73),
                            ("wrapup_backend", 88, 95)]:
        functions[key] = dict(calls=1, first_ns=start, last_ns=end, inclusive_ns=end - start,
                              self_ns=end - start)
    functions["main_control"]["self_ns"] -= 11
    return dict(valid=True, elapsed_ns=100, document_ns=45, first_paragraph_ns=54,
                functions=functions)


def encode(data):
    return m.PROFILE_PREFIX + json.dumps(data).encode() + b"\n"


class Profiles(unittest.TestCase):
    def test_disabled_and_valid_log(self):
        self.assertIsNone(m.parse_profile(b"This is LuaHBTeX"))
        item = record()
        self.assertEqual(m.parse_profile(b"log\n" + encode(item) + b"end"), item)
        self.assertGreater(item["functions"]["main_control"]["inclusive_ns"],
                           item["functions"]["main_control"]["self_ns"])

    def test_invalid_incomplete_or_duplicated(self):
        item = record()
        duplicate = encode(item) * 2
        inflated = copy.deepcopy(item)
        inflated["functions"]["macro_call"].update(calls=1, self_ns=70, inclusive_ns=70)
        missing = copy.deepcopy(item)
        del missing["functions"]["line_break"]
        for data in (encode({"valid": False}), duplicate, encode(missing), encode(inflated),
                     encode(dict(item, document_ns=80)), encode(dict(item, elapsed_ns=-1)),
                     encode(item)[:-4]):
            with self.subTest(length=len(data)), self.assertRaisesRegex(RuntimeError, "Invalid"):
                m.parse_profile(data)

    def test_switch_and_phase_checks_include_every_pass(self):
        timed = {"tool": "engine", "profile": record()}
        silent = {"tool": "engine"}
        sample = {"passes": 2, "pages": [{}], "processes": [timed, {"tool": "bibtex"}, timed]}
        profile.check_sample(sample, True)
        with self.assertRaisesRegex(RuntimeError, "unsolicited"):
            profile.check_sample(sample, False)
        with self.assertRaisesRegex(RuntimeError, "Missing"):
            profile.check_sample(dict(sample, processes=[silent, timed]), True)
        with self.assertRaisesRegex(RuntimeError, "page"):
            profile.check_sample(dict(sample, pages=[{}, {}]), True)
        with self.assertRaisesRegex(RuntimeError, "direct Lua"):
            profile.check_sample(sample, True, "effects")
        timed["profile"]["first_paragraph_ns"] = 0
        profile.check_sample(sample, True, "table")
        with self.assertRaisesRegex(RuntimeError, "boundaries"):
            profile.check_sample(sample, True, "core")
        timed["profile"]["first_paragraph_ns"] = 54
        timed["profile"]["document_ns"] = 0
        with self.assertRaisesRegex(RuntimeError, "boundaries"):
            profile.check_sample(sample, True)

    def test_overhead_uses_full_pairs_and_never_sums_inclusive_times(self):
        data = record()
        for key in ("first_paragraph_ns", "elapsed_ns", "document_ns"):
            data[key] *= 1000000
        for f in data["functions"].values():
            for key in ("first_ns", "last_ns", "self_ns", "inclusive_ns"):
                f[key] *= 1000000
        row = dict(reference={"ms": 200}, off={"ms": 201},
                   on={"ms": 208, "processes": [{"profile": data}, {"profile": data}]})
        result = profile.summarize([row] * 30)
        self.assertEqual(result["off_minus_reference"]["median_delta_ms"], 1)
        self.assertEqual(result["on_minus_off"]["ci95_ms"], [7, 7])
        self.assertEqual(result["median_self_ms"]["main_control"], 88)
        self.assertEqual(result["median_preamble_ms"], 40)
        self.assertEqual(result["median_unattributed_ms"], 40)
