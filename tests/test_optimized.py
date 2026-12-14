# SPDX-License-Identifier: GPL-2.0-or-later

import unittest

from tools import bench_optimized as experiment, build_twins as native


class MatchedOptimization(unittest.TestCase):
    def test_preserve_the_correctness_recipe(self):
        default = native.recipe(3)
        self.assertEqual(default[0], ["../source/configure", *native.CONFIGURE])
        for mode, flags in native.OPTIMIZATIONS.items():
            recipe = native.recipe(3, mode)
            self.assertIn("CFLAGS=" + flags, recipe[0])
            self.assertIn("CXXFLAGS=" + flags, recipe[0])
            self.assertEqual(recipe[1:], default[1:])
            self.assertEqual("LDFLAGS=-flto=2" in recipe[0], mode == "O3-lto")
        with self.assertRaises(KeyError):
            native.recipe(2, "native")

    def test_real_commands_take_priority_over_configure_lines(self):
        lines = ["gcc -O3 -flto=2 -c a.c -o a.o", "libtool: compile:  g++ -O3 -flto=2 -c b.cc -o b.o",
                 "./CXXLD.sh: g++ -O3 -flto=2 -o luahbtex a.o b.o"]
        flags = "-O3 -flto=2"
        commands = experiment.commands("\n".join(lines), flags)
        self.assertEqual(experiment.commands("\n".join(reversed(lines)), flags), commands)
        for i in range(len(lines)):
            for changed in ("", lines[i].replace("-O3", "-O2"), lines[i] + " -O0",
                            lines[i].replace("-flto=2", ""), lines[i] + " -fno-lto"):
                test = lines.copy()
                test[i] = changed
                with self.subTest(line=changed), self.assertRaises(ValueError):
                    experiment.commands("\n".join(test), flags)
        with self.assertRaisesRegex(ValueError, "final link"):
            experiment.commands("\n".join(lines + lines[-1:]), flags)

    def test_interval_and_tail_require_enough_pairs(self):
        pair = {"reference": {"ms": 4}, "candidate": {"ms": 3}}
        for count in (1, 19, 20, 29, 30):
            stats = experiment.paired([pair] * count)
            self.assertEqual(stats["reference"]["p95_ms"], 4 if count >= 20 else None)
            self.assertEqual(stats["ci95_ms"], [1, 1] if count >= 30 else None)

    def test_complete_cost_counts_each_preparation_and_edit_once(self):
        trace = [dict(phase=str(i), builds={role: dict(ms=i+1, peak_rss_kib=10+i)
                                           for role in native.PROGRAMS}) for i in range(8)]
        result = experiment.summary([trace])
        self.assertEqual(result["edits"]["reference"]["p50_ms"], 33)
        self.assertEqual(result["complete"]["candidate"]["p50_ms"], 36)
        self.assertEqual(result["complete"]["candidate"]["max_peak_rss_kib"], 17)
        with self.assertRaises(ValueError):
            experiment.summary([trace, trace[:-1]])
