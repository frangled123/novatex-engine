# SPDX-License-Identifier: GPL-2.0-or-later
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools import stream_profile, stream_trials, verify_stream as stream
from tools.native_controls import clean_controls

CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")


class Stream(unittest.TestCase):
    def test_delivery_and_request_clocks(self):
        study = stream.study
        f = study.f
        cases = f.read(f.DATA/"round25/audit25.json", "audit", False)["cases"]
        for name, keys in stream_trials.SETS.items():
            info = study.header(name, **stream_trials.OPTIONS)
            data = f.study.source.read(f.DATA/"round30"/(name+".json"), stream_trials.PINS[name])

            def check():
                study.check(data, name, cases, info, keys, study.bench.POLICY)

            check()
            pairs = f.results.pairs(data)
            for arm, costs in study.budgets(data).items():
                self.assertEqual(sum(costs.values())-costs["verification_and_driver"],
                                 sum(sum(rows[arm]) for rows in pairs.values()))
            data["groups"][0]["request_ns"][0] = 1
            with self.assertRaises(ValueError):
                check()

    def test_checked_controls(self):
        source = stream.study.f.study.source
        root = source.DATA/"round30"
        audit = source.read(root/"audit.json", "3f6c9eea35cb16115dc5865ea5c12be2505b834ce5431565dee89430514f1f50")
        plain = source.read(root/"ordinary.json", "e236fda82c1866f474cfd4a75d293a0c4e045fa577f4e78093f97442610769c9")
        self.assertTrue(audit["audit"] and not plain["audit"])
        self.assertEqual(plain["binary"], stream_trials.BINARY)
        self.assertNotEqual(audit["binary"], plain["binary"])
        self.assertEqual(audit["stock"], plain["stock"])
        self.assertEqual(audit["faults"], plain["faults"])
        self.assertEqual(len(plain["faults"]), 4)
        for data in (audit, plain):
            self.assertTrue(data["complete"])
            self.assertEqual(data["interrupt"], [4, 4])
            self.assertEqual(len(data["tests"]), 14)
            self.assertEqual(data["tests"]["cross"], data["tests"]["again"])
            self.assertEqual(data["warmup"]["pdf"], data["tests"]["shape"]["pdf"])
        for name, item in audit["tests"].items():
            other = plain["tests"][name]
            self.assertEqual(item["marks"], other["marks"])
            self.assertEqual(len(item["counts"]), item["passes"])
            self.assertEqual(other["counts"], [None]*item["passes"])
            for c in item["counts"]:
                fields = " ".join(f"{k}={n}" for k, n in c.items())
                self.assertEqual(stream.decode(("NVSTREAM "+fields).encode()), c)
        self.assertGreater(audit["tests"]["align"]["counts"][0]["special"], 0)
        self.assertGreater(audit["tests"]["cross"]["counts"][0]["resume"], 0)

    def test_sampler_and_user_wait(self):
        source = stream.study.f.study.source
        root = source.DATA/"round30"
        runs = source.read(root/"cli.json", "4e3123d80f64f8380998020e820ef56d215a4796519a436026b61c5b29f3a91f")
        self.assertEqual([r["edit"] for r in runs], [e[0] for e in stream_profile.bench_edits.history()])
        self.assertEqual(len({r["revision"] for r in runs}), 6)
        for row in runs:
            self.assertLess(row["draft"]["elapsed_ms"], row["verified"]["elapsed_ms"])
            self.assertLess(row["verified"]["elapsed_ms"], row["wall_ns"]/1e6)
            self.assertEqual([c["stage"] for c in row["calls"]], ["preview"]*2+["clean"]*2+["full"]*2)
        data = source.read(root/"profile.json", "7b9563289bec62ce981601a52402e0cddc223050035cb32f395637bf42d38834")
        report = stream_profile.summarize(data)
        self.assertEqual(report["total"]["all"], 37745)
        data["cases"]["logbook"]["pc"][0]["samples"] += 1
        with self.assertRaises(ValueError):
            stream_profile.summarize(data)

    def test_no_dropped_or_double_counted_words(self):
        counts = dict.fromkeys(stream.FIELDS, 2)
        counts["read"] = 14

        def line():
            return ("NVSTREAM "+" ".join(f"{k}={n}" for k, n in counts.items())).encode()

        self.assertEqual(stream.decode(line()), counts)
        for key in ("read", "scan", "substitute", "resume"):
            counts[key] += 1
            with self.assertRaises(ValueError):
                stream.decode(line())
            counts[key] -= 1

    def test_audit_is_separate_and_guards_are_not_charged_twice(self):
        row = ["stream", "id", 100, 2, 999, 0, 15, 30, 5]
        group = dict(rounds=[[[50, 30], [], "hash"]], request_ns=[120],
                     blocks=[dict(steps=[[row]], costs=[[10, 3]])])
        data = dict(groups=[group], arms=["stream"])
        self.assertEqual(stream.study.budgets(data)["stream"],
                         dict(open_close=13, launches=80, other_delivery=15, publish=5, verification_and_driver=20))
        for duration in (84, 121):
            row[2] = duration
            with self.assertRaises(ValueError):
                stream.study.budgets(data)

    def test_withdrawal_and_previous_use_same_switches(self):
        arms = stream_trials.DIRECT
        self.assertEqual(arms["withdraw"], arms["bulk"])
        self.assertEqual(arms["stream"], dict(arms["withdraw"], NOVATEX_STREAM="1"))
        self.assertEqual(arms["off"], {})
        self.assertEqual(stream_trials.OPTIONS["policies"], ("ABfixed25", "ABauto25"))

    @unittest.skipUnless(CC, "C compiler unavailable")
    def test_native_continuations(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(clean_controls, tmp)
        src = Path(__file__).with_name("stream_control.c")
        for mode, extra in (("plain", []), ("audit", ["-DNVCP_AUDIT"])):
            binary = Path(tmp.name)/f"stream-{mode}.exe"
            subprocess.run([CC, "-std=c11", "-O2", *extra, "-I", stream.build.ROOT/"engine",
                            src, "-o", binary], check=True, timeout=60)
            subprocess.run([binary], cwd=tmp.name, check=True, timeout=30)
