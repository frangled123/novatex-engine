# SPDX-License-Identifier: GPL-2.0-or-later
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools import stream_trials, verify_stream as stream

CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")


class Stream(unittest.TestCase):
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
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp)/"stream.exe"
            src = Path(__file__).with_name("stream_control.c")
            for extra in ([], ["-DNVCP_AUDIT"]):
                subprocess.run([CC, "-std=c11", "-O2", *extra, "-I", stream.build.ROOT/"engine",
                                src, "-o", binary], check=True, timeout=60)
                subprocess.run([binary], cwd=tmp, check=True, timeout=30)
