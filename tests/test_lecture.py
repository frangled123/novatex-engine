# SPDX-License-Identifier: GPL-2.0-or-later
"""Fixed input histories, search evidence and diagnostic accounting. No engine required."""

from collections import Counter
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import lecture_edits as edits, lecture_memory as memory, novatex_cli as cli
from tools import novatex_state as state, probe_edit as probe


class Histories(unittest.TestCase):
    def test_predeclared_revisions_and_order(self):
        plans = {
            ("shuttle", True): "1a4896dbcbde7a642fc2e73717a933e45f66a431f6297ffc5d7da80945c50cc6",
            ("shuttle", False): "e724e65f25c5e9ccccd6f6fcf7209e6bec018af7e3e494ec0c2b684eb54ea899",
            ("loom", True): "622523eef5e30f6ce9d3dd140f9b3415806fa00fe14aa53d5bed4c70593aee21",
            ("loom", False): "d8597a5f0215070ee6f9d308dc051730440cb25172319b2d1d773a26e21b6a5b",
            ("echo", False): "e16c61c907a58dbb510b73cc7979cb15f91871a3ef06a1ad16cb2e7bbc12f734",
            ("grid", False): "f3998dccf915112c32fbff568e64d35f5957f679ca4e132e3c5fc8b0ea595d57",
            ("session", False): "00a61d73a1df7f14ec7d11be7ec898befb650c21fd89588fdb9f760172383ab7",
            ("holdout", False): "42c447d4d8d626c6eadcf952d3b2d6c897d04f65760ecf3695338d87492eb5c6",
        }
        for (case, short), digest in plans.items():
            with self.subTest(case=case, short=short):
                self.assertEqual(edits.plan(case, 30, short), digest)
        # The compressed PNG bytes depend on the host zlib. Pin the order
        # here and the actual bytes in the comparison report on that host.
        self.assertEqual([label for label, _ in edits.history("canopy")],
                         ["first", "preamble", "early", "middle", "late", "external"])

    def test_each_edit_is_distinct_and_limited_to_one_source(self):
        for case in ("shuttle", "loom"):
            seen, counts = set(), Counter()
            for label, files in edits.history(case):
                if label in edits.EDITS:
                    changes = [p for p in files if previous[p] != files[p]]
                    self.assertEqual(len(changes), 1)
                    self.assertEqual(changes[0] == "main.tex", label == "main")
                    seen.add(edits.bp.daily.bench_edits.identify(files)["revision"])
                    counts[label] += 1
                if label == "grow":
                    self.assertNotIn(br"\newpage", files["records/notes.tex"])
                previous = files
            expected = 3 if case == "shuttle" else 2
            self.assertEqual((len(counts), set(counts.values()), len(seen)), (expected, {30}, 30*expected))


class Searches(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.names = ["a", "article.cls", "b", "c", "d", "e", "f"]
        for name in ("article.cls", "b", "e"):
            (self.root / name).touch()

    def query(self, args, **kwargs):
        paths = [name if (self.root / name).is_file() else "" for name in args[3:]]
        return subprocess.CompletedProcess(args, paths.count(""), ("\n".join(paths)+"\n").encode(), b"")

    def search(self, fn, parallel=True):
        with patch.object(subprocess, "run", fn):
            return state.search("kpsewhich", {}, self.root, self.names, parallel)

    def test_ordered_groups_keep_every_negative_slot_and_recheck_on_a_new_shadow(self):
        old, raw = self.search(self.query, False)
        self.assertEqual(raw[0], tuple(self.names))
        paths, evidence = self.search(self.query)
        self.assertEqual(set(paths), set(old))
        self.assertEqual([g[:-1] for g, _, _ in evidence], [("a", "b"), ("c", "d"), ("e", "f")])
        self.assertEqual([code for _, code, _ in evidence], [1, 2, 1])
        self.assertEqual(evidence[1][2], b"\n\narticle.cls\n")
        (self.root / "c").touch()
        self.assertNotEqual(self.search(self.query)[1], evidence)

    def test_no_partial_success_on_inconsistent_class_warning_or_timeout(self):
        folder = self.root / "new"
        folder.mkdir()
        (folder / "article.cls").touch()
        for error, reason in (("alias", "inconsistent-class"), ("warning", "stderr"), ("timeout", None)):
            def run(args, **kwargs):
                result = self.query(args)
                if "c" in args:
                    if error == "timeout":
                        raise subprocess.TimeoutExpired("kpsewhich", 10)
                    if error == "alias":
                        result.stdout = result.stdout.replace(b"article.cls", b"new/article.cls")
                    else:
                        result.stderr = b"warning"
                return result

            with self.subTest(error=error):
                if reason:
                    with self.assertRaisesRegex(state.Unobserved, reason):
                        self.search(run)
                else:
                    with self.assertRaises(subprocess.TimeoutExpired):
                        self.search(run)

    def test_switch_is_preview_only(self):
        for args in ([], ["--full", "--engine-session", "."], ["--preview", "--engine-session", ".", "--audit"]):
            with patch.object(sys, "argv", ["cli", "--parallel-lookups", *args]), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exit:
                cli.main()
            self.assertEqual(exit.exception.code, 2)


class Diagnostics(unittest.TestCase):
    def test_foreground_time_is_exclusive_and_does_not_include_parallel_work_twice(self):
        clock = probe.Clock()
        with clock.charge("tools"):
            with clock.charge("read"):
                clock.background["lookup"] += 500
        report = clock.report()
        self.assertEqual(sum(report["ns"].values()), report["wall_ns"])
        self.assertEqual(report["parallel_work_ns"], {"lookup": 500})
        self.assertNotIn("lookup", report["ns"])

    def test_fork_requires_matching_wait(self):
        lines = ["2.000 ftruncate(3, 0) = 0 <0.001>", "2.002 clone(...) = 9 <0.003>",
                 "2.005 wait4(9, ...) = 8 <0.010>"]
        self.assertIsNone(probe.fork_cost(lines))
        lines[-1] = "2.005 wait4(9, ...) = 9 <0.010>"
        self.assertEqual(probe.fork_cost(lines), dict(reset=2000000, fork=3000000, child=10000000))

    def test_separate_rollups_and_missing_samples(self):
        data = memory.rollup(["Rss: 30 kB", "Pss: 20 kB", "Private_Clean: 1 kB",
                              "Private_Dirty: 9 kB", "Shared_Dirty: 4 kB"])
        self.assertEqual(data, dict(rss=30, pss=20, private=10))
        observer = memory.Memory(None)
        with patch.object(memory.live_rss, "parents", side_effect=OSError):
            observer.sweep(0, "cli")
        self.assertIsNone(observer.report()["peaks_kib"]["pss"])
        observer.samples.append(dict(sum=data, missing=False, cost_us=19))
        self.assertEqual(observer.report()["missing"], 1)
        self.assertEqual(observer.report()["peaks_kib"], data)
        self.assertIsNone(observer.released())
