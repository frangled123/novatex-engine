# SPDX-License-Identifier: GPL-2.0-or-later
"""Controls for portable dependency identity and per-child measurements."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import bench, bench_edits, measurements


class Inputs(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)

    def collect(self, machine="private-user", contents=("one", "two"), order="aba", external=False):
        root = self.root / machine
        project = root / "job"
        project.mkdir(parents=True, exist_ok=True)
        paths = {}
        for tag, text in zip("ab", contents):
            folder = root / tag / "texmf" if external else project / tag
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / "identical.sty"
            path.write_text(text)
            paths[tag] = path if external else path.relative_to(project)
        (project / "main.fls").write_text("".join(f"INPUT {paths[k]}\n" for k in order))
        (project / "main.log").write_text("")
        result = bench_edits.tex_inputs(project)
        for private in [str(self.root), machine, "a/identical", "b/identical"]:
            self.assertNotIn(private, json.dumps(result))
        return result

    def test_preserve_same_name_and_read_order(self):
        result = self.collect()
        self.assertEqual(result["recorder_order"], [0, 1, 0])
        a, b = result["files"]
        self.assertEqual(a["name"], b["name"])
        self.assertNotEqual(a["source_id"], b["source_id"])
        self.assertEqual([a["sha256"], b["sha256"]], [bench.sha(b"one"), bench.sha(b"two")])
        reverse = self.collect(order="baa")
        self.assertEqual(reverse["files"], result["files"])
        self.assertEqual(reverse["recorder_order"], [1, 0, 0])
        self.assertNotEqual(measurements.digest(result), measurements.digest(reverse))

    def test_relocation_and_mutation_do_not_rekey_sources(self):
        for external in (False, True):
            with self.subTest(external=external):
                same = self.collect(contents=("one", "one"), external=external)
                self.assertEqual(same, self.collect(machine="other-user", contents=("one", "one"),
                                                    external=external))
                a, b = same["files"]
                self.assertEqual(a["sha256"], b["sha256"])
                self.assertNotEqual(a["source_id"], b["source_id"])
                changed = self.collect(contents=("new", "one"), external=external)
                self.assertEqual(changed["files"][1], b)
                self.assertEqual(changed["files"][0], dict(a, sha256=bench.sha(b"new")))

    def test_focused_pair_rebuilds_the_real_predecessor(self):
        full = list(bench_edits.history())
        for i, (name, _, _) in enumerate(full[1:], 1):
            seed, edit = bench_edits.select_history(name)
            self.assertEqual(seed[1], full[i - 1][1])
            self.assertEqual(edit, full[i])


class Workloads(unittest.TestCase):
    def test_lua_write_missing_or_duplicated(self):
        for count in (1, 3):
            def compile_with_wrong_writes(engine, source, folder):
                (folder / "main.events").write_bytes(b"survey\n" * count)
                (folder / "main.fls").write_text("")
                (folder / "main.log").write_text("")
                return {"passes": 2, "aux": {}}

            with self.subTest(count=count), patch.object(bench, "compile_document",
                                                         side_effect=compile_with_wrong_writes):
                with self.assertRaisesRegex(RuntimeError, "one Lua file write"):
                    bench.measure("effects", {"reference": "fake"}, 1, 0, 120)

    def test_bibtex_warning_even_after_zero_exit(self):
        def run(cmd, folder, samples=None):
            if cmd[0] == "bibtex":
                (folder / "main.blg").write_text("Warning--I didn't find a database entry")
            else:
                (folder / "main.log").write_text("")

        with tempfile.TemporaryDirectory() as temp, patch.object(bench, "run", side_effect=run), \
                patch.object(bench, "executable", return_value="bibtex"):
            folder = Path(temp)
            (folder / "sources.bib").write_text("")
            with self.assertRaisesRegex(RuntimeError, "BibTeX warning"):
                bench.compile_document("fake", b"", folder)


class Measurement(unittest.TestCase):
    def test_statistics_keep_pairing_and_outliers(self):
        pairs = [({"ms": i + 10}, {"ms": i}) for i in range(29)]
        self.assertIsNone(measurements.paired_summary(pairs)["ci95_ms"])
        pairs.append(({"ms": 10000}, {"ms": 1}))
        result = measurements.paired_summary(pairs)
        self.assertEqual(result, {"n": 30, "median_delta_ms": 10, "ci95_ms": [10, 10]})
        self.assertEqual(measurements.paired_summary(list(reversed(pairs)))["n"], 30)
        self.assertEqual(len(pairs), 30)

    def test_per_process_peak_and_timeout(self):
        # A Windows venv python.exe is a redirector. Measure the interpreter
        # doing the allocation and prove the queried process owns that memory.
        interpreter = sys._base_executable if measurements.WINDOWS_RSS else sys.executable
        observed = []
        query = measurements.windows_peak_kib

        def record(child):
            observed.append(child.pid)
            return query(child)

        with tempfile.TemporaryDirectory() as temp:
            samples = []
            for size in (32, 1):
                # Zero-filled virtual memory need not enter the working set.
                # Dirty every page and keep the allocation alive until exit.
                program = ("import os\n"
                           f"data = bytearray({size} * 1024 * 1024)\n"
                           "data[::4096] = b'x' * (len(data) // 4096)\n"
                           "print(os.getpid(), len(data))")
                cmd = [interpreter, "-S", "-c", program]
                with patch.object(measurements, "windows_peak_kib", record):
                    child = measurements.timed_process(cmd, temp, os.environ, samples)
                self.assertEqual(child.returncode, 0)
                pid, length = map(int, child.stdout.split())
                self.assertEqual(length, size * 1024 * 1024)
                if measurements.WINDOWS_RSS:
                    self.assertEqual(observed[-1], pid)
                    print("Direct Windows process", size, "MiB allocation",
                          samples[-1]["peak_rss_kib"], "KiB peak", flush=True)
            if measurements.RSS_SUPPORTED:
                self.assertGreaterEqual(samples[0]["peak_rss_kib"], 32 * 1024)
                self.assertGreater(samples[0]["peak_rss_kib"], samples[1]["peak_rss_kib"])
                self.assertGreater(samples[1]["peak_rss_kib"], 0)
            else:
                self.assertIsNone(samples[0]["peak_rss_kib"])
            with self.assertRaises(subprocess.TimeoutExpired):
                measurements.timed_process([interpreter, "-S", "-c", "import time; time.sleep(5)"],
                                           temp, os.environ, samples, timeout=.05)
            self.assertEqual(len(samples), 3)
