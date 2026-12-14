# SPDX-License-Identifier: GPL-2.0-or-later
"""Adversarial controls for the independent-project trial."""

from copy import deepcopy
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import zlib

from tools import bench_parallel as parallel


class WorkerOrder(unittest.TestCase):
    def test_reverse_completion_is_delivered_in_submission_order(self):
        done = threading.Event()

        def reversed_job(key, epoch, fd):
            if key == "first":
                self.assertTrue(done.wait(5))
                return dict(key=key, start_ns=1, finish_ns=4)
            done.set()
            return dict(key=key, start_ns=2, finish_ns=3)

        with patch.object(parallel, "launch", side_effect=reversed_job):
            row = parallel.schedule([("first",), ("second",)], 2)
        self.assertEqual(row["completion"], ["second", "first"])
        self.assertEqual(row["active"], 2)
        self.assertEqual([r["key"] for r in row["processes"]], ["first", "second"])

    def test_wrong_order_or_cross_project_write(self):
        log = [f"NV12-{kind}-Cove-{n}" for n in (1, 2) for kind in ("BEGIN", "LUA", "END")]
        events = b"NV12-LUA-Cove-1\nNV12-LUA-Cove-2\n"
        self.assertEqual(parallel.check_trace("Cove", "\n".join(log), events), log)
        for writes in (events.replace(b"Cove", b"Dune"), events[:-1], events + events):
            with self.assertRaisesRegex(RuntimeError, "write"):
                parallel.check_trace("Cove", "\n".join(log), writes)
        log[1], log[2] = log[2], log[1]
        with self.assertRaisesRegex(RuntimeError, "order"):
            parallel.check_trace("Cove", "\n".join(log), events)

    def test_equal_pages_still_require_bytes_object_order_and_reads(self):
        before = dict(key="Alder", pages=[{"text": "same"}], objects=[(3, 0), (1, 0)],
                      pdf_sha256="first", manifest_sha256="ordered reads")
        for key, value in (("pdf_sha256", "other"), ("objects", [(1, 0), (3, 0)]),
                           ("manifest_sha256", "other")):
            with self.assertRaisesRegex(RuntimeError, key):
                parallel.verify(before, dict(before, **{key: value}))

    def test_wrong_or_reordered_diagnostic(self):
        before = dict(key="line9", diagnostic="./main.tex:9:", exit=1)
        for key, value in (("key", "line10"), ("exit", 0), ("diagnostic", "./main.tex:10:")):
            with self.assertRaises(RuntimeError):
                parallel.verify(before, dict(before, **{key: value}))

    def test_resources_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cache = root / "data.luc"
            cache.write_bytes(b"one")
            digest = parallel.snapshot(root)
            cache.write_bytes(b"two")
            self.assertNotEqual(parallel.snapshot(root), digest)


class Compression(unittest.TestCase):
    def test_correct_alternative_falls_back_but_corrupt_or_reordered_fails(self):
        source = b"reading" * 40
        raw = zlib.compress(source, 1)
        self.assertNotEqual(zlib.compress(source, 9), raw)
        documents = {"Dune": raw}
        with patch.object(parallel, "streams", return_value=[(8, 0, raw, source)]):
            checks = parallel.probe_compression(documents)
            self.assertEqual(len(checks), 3)
            for row in checks:
                self.assertEqual(row["fallback"], [["Dune", 8, "different-deflate-bytes"]])
            for number, data in ((8, zlib.compress(b"bad")), (3, raw)):
                with patch.object(parallel, "compress", return_value=("Dune", number, data)), \
                        self.assertRaises(RuntimeError):
                    parallel.probe_compression(documents)


class Sampling(unittest.TestCase):
    def test_no_proc_access_off_linux(self):
        with patch.object(parallel.sys, "platform", "darwin"), \
                patch.object(Path, "is_file", side_effect=AssertionError), parallel.Peak() as peak:
            self.assertIsNone(peak.write)
        self.assertEqual(peak.record["unavailable"], "linux-only")
        self.assertIsNone(peak.record["peak_engines_kib"])

    def test_missing_procfs(self):
        with patch.object(parallel.sys, "platform", "linux"), \
                patch.object(parallel.measurements, "POSIX_RSS", True), \
                patch.object(Path, "is_file", return_value=False), parallel.Peak() as peak:
            self.assertIsNone(peak.write)
        self.assertEqual(peak.record["unavailable"], "missing-procfs")

    def test_rss_of_live_workers_only(self):
        with patch.object(Path, "read_text", side_effect=["VmRSS: 123 kB\n", FileNotFoundError,
                                                         "VmRSS: 70 kB\n"]):
            self.assertEqual(parallel.engine_rss([11, 12, 13]), 193)

    def test_sampled_real_child_when_supported(self):
        with tempfile.TemporaryDirectory() as folder, parallel.Peak() as peak:
            result = parallel.measurements.timed_process(
                [parallel.sys.executable, "-S", "-c", "import time; time.sleep(.25)"],
                folder, os.environ, [], pid_fd=peak.write)
        self.assertEqual(result.returncode, 0)
        if peak.write is None:
            self.assertIn(peak.record["unavailable"], ("linux-only", "missing-procfs"))
        else:
            self.assertGreater(peak.record["peak_engines_kib"], 0)

    def test_statistics_require_matched_blocks_and_ignore_warmup(self):
        self.assertEqual(parallel.distribution(list(range(1, 21)))["p95"], 19)
        self.assertIsNone(parallel.distribution([1, 2, 3])["p95"])
        self.assertIsNone(parallel.distribution([100, None]))
        rows = [dict(verified=True, group="warmup")]
        for index in range(30):
            for width in parallel.ORDERS[index % 6]:
                rows.append(dict(group="run", workers=width, index=index, verified=True,
                                 documents_per_second=width, elapsed_ms=4000 / width, active=width,
                                 processes=[dict(peak_rss_kib=128, ms=1000, latency_ms=1200)] * 4,
                                 memory={"peak_engines_kib": None},
                                 output_order=parallel.DOCUMENTS, outputs_sha256="same"))
        summary = parallel.summarize(rows)["4"]
        self.assertEqual(summary["documents_per_second"]["n"], 30)
        self.assertEqual(summary["latency_ms"]["n"], 120)
        self.assertIsNone(summary["simultaneous_peak_kib"])
        self.assertEqual(summary["paired_batch_savings_ms"]["ci95_ms"], [3000, 3000])
        for key, bad in (("verified", False), ("outputs_sha256", "other"), ("output_order", [])):
            changed = deepcopy(rows)
            changed[-1][key] = bad
            with self.assertRaises(RuntimeError):
                parallel.summarize(changed)
        with self.assertRaisesRegex(RuntimeError, "blocks"):
            parallel.summarize(rows[:-1])
