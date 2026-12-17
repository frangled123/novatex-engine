# SPDX-License-Identifier: GPL-2.0-or-later
from contextlib import redirect_stdout
from io import StringIO
import json
from statistics import mean, median
import unittest

from tools import check_lua_startup as check, lua_trace as trace


class AttributionTests(unittest.TestCase):
    def setUp(self):
        # A protected loader failure followed by a successful module and four
        # consumers. The two read calls lie inside other timed intervals.
        events = [
            "1 0 main luaotfload.lua 0 150 0",
            "2 1 require ffi 1 2 0",
            "3 1 resolve ffi 2 3 0",
            "4 1 run ffi 3 4 1",
            "5 1 find mod 4 20 1",
            "path 5 1 2 3 6 4 1 2 1 2 1 1 9 9",
            "6 1 loadfile mod.lua 20 45 1",
            "7 6 file mod.lua 21 44 1",
            "8 7 compile mod.lua 22 42 1",
            "9 8 read - 25 32 4",
            "10 1 chunk mod.lua 45 145 0",
        ]
        for j in range(4):
            i, t = 11+3*j, 50+20*j
            events.extend([f"{i} 10 data UnicodeData.txt {t} {t+5} 5000",
                           f"{i+1} {i} data_read - {t+1} {t+4} 5000",
                           f"{i+2} 10 match UnicodeData.txt {t+6} {t+18} 5000"])
        self.raw = b"NV14 begin 22 0\n" + "".join("NV14 "+e+"\n" for e in events).encode() + b"NV14 end\n"
        self.rec = [("before.lua", 2, "source", 2)]*3 + [("mod.lua", 5, "source", 5)]
        self.rec.extend([("UnicodeData.txt", 5000, "data", 5000)]*4)

    def test_exclusive_search_read_and_nested_execution(self):
        result = trace.account(self.raw, self.rec)
        ns = dict(zip(trace.PHASES, result["phases"]))
        self.assertEqual(sum(ns.values()), 150)
        self.assertEqual((ns["compile"], ns["read"], ns["buffer"], ns["match"]), (13, 19, 8, 48))
        self.assertEqual((ns["repeat_failed"], ns["repeat_opened"], ns["path_rest"]), (2, 4, 4))
        self.assertEqual(result["counts"]["reread_bytes"], 15000)
        self.assertEqual(dict(zip(trace.VIEWS, result["views"]))["reread"], 15)

    def test_corrupt_trace_never_becomes_free_time(self):
        for before, after in ((b"22 0\n", b"22 1\n"), (b"22 0\n", b"21 0\n"),
                              (b"NV14 end", b""), (b"9 8 read", b"8 8 read"),
                              (b"25 32 4", b"25 32 3"), (b"25 32 4", b"25 43 4"),
                              (b"45 145", b"44 145"), (b"run ffi", b"run other"),
                              (b"chunk mod.lua", b"chunk changed.lua"),
                              (b"1 2 3 6 4", b"1 2 3 16 4"), (b"path 5", b"path 4"),
                              (b"match UnicodeData.txt", b"match -")):
            with self.subTest(before=before, after=after), self.assertRaises(ValueError):
                trace.account(self.raw.replace(before, after), self.rec)
        for records in (self.rec[:-1], self.rec+[self.rec[-1]], self.rec[:3]+self.rec[4:]):
            with self.assertRaisesRegex(ValueError, "Recorder"):
                trace.account(self.raw, records)

    def test_parser_prefix_accounts_for_comment_and_bom(self):
        for data, n in ((b"abc", 3), (b"#!test\nab", 3), (b"\xef\xbb\xbfabc", 3),
                        (b"\xef\xbb\xbf#abc", 1), (b"", 0)):
            self.assertEqual(trace.parser_size(data), n)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(check.DATA.read_text())
        self.plan = check.corpus.register()["projects"]

    def test_public_observations_and_rotation(self):
        check.validate(self.data, self.plan)
        self.assertEqual(sum(len(p.get("runs", [])) for p in self.data["projects"]), 81)
        self.assertEqual([p["id"] for p in self.data["projects"] if "stop" in p], ["xiaoshan"])

    def test_summary_gives_each_project_one_vote(self):
        with redirect_stdout(StringIO()):
            results = check.summarize(self.data, starts=True)
        for i in (0, 1):
            projects = [results[p["id"]][i] for p in self.plan if p["id"] != "xiaoshan"]
            for k in ("main%", "noise", "repeat%"):
                self.assertAlmostEqual(results["all"][i][k], mean(r[k] for r in projects))

    def test_wrong_pdf_pass_revision_order_or_accounting(self):
        for change in ("diff", "pass", "rotation", "revision", "project", "ns", "bytes"):
            data = json.loads(check.DATA.read_text())
            item = data["projects"][0]
            if change == "diff":
                item["runs"][1][1][1] = "other"
            elif change == "pass":
                item["runs"][1][1].pop()
            elif change == "rotation":
                item["runs"].reverse()
            elif change == "revision":
                item["revisions"].reverse()
            elif change == "project":
                data["projects"].pop()
            elif change == "ns":
                item["runs"][2][1][2][2] += 1
            elif change == "bytes":
                data["counts"]["module_bytes"] += 1000
            with self.subTest(change=change), self.assertRaises(ValueError):
                check.validate(data, self.plan)

    def test_sum_processes_before_taking_medians(self):
        runs = self.data["projects"][0]["runs"]
        values, noise = [], []
        for j in (0, 3, 6):
            by_mode = {run[0]: run[1] for run in runs[j:j+3]}
            stock, off, on = (by_mode[k][0] for k in check.MODES)
            noise.append(max(abs(stock-off)/stock, abs(off-on)/off))
            values.append(sum(sample[1] for sample in by_mode["on"][2:])/on)
        result = check.measure(runs, 0)
        self.assertAlmostEqual(result["main%"], 100*median(values))
        self.assertAlmostEqual(result["noise"], 100*median(noise))
