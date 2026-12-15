# SPDX-License-Identifier: GPL-2.0-or-later
import unittest

from tools import bench_workers as workers


class WorkerSeries(unittest.TestCase):
    def test_100_edits_have_independent_projects_and_recovery(self):
        events = list(workers.plan(100, 19))
        rows = [e for e in events if e["kind"] == "run"]
        self.assertEqual(len(rows), 102)
        self.assertEqual([e["index"] for e in rows if e["seed"]], [0, 51])
        self.assertEqual([e["level"] for e in rows[:4]], [64, 71, 64, 71])
        self.assertNotEqual(rows[0]["source"], rows[51]["source"])
        self.assertNotEqual(rows[0]["station"], rows[51]["station"])
        kinds = [e["kind"] for e in events]
        self.assertEqual(kinds.count("cancel"), 1)
        self.assertEqual(kinds.count("switch"), 1)
        self.assertGreater(kinds.count("rotate"), 0)
        for i, event in enumerate(kinds):
            if event in ("cancel", "switch", "rotate"):
                self.assertEqual(kinds[i+1], "open")
        self.assertEqual(kinds[-1], "end")

    def test_stale_wrong_worker_and_missing_or_mutated_output(self):
        load = dict(hits=0, downloaded=1, repaired=0, resource_bytes=1, compilations=0, module_ms=None)
        initial = dict(worker=1, kind="format", instance=1, elapsed_ms=12, init_ms=2, stage_ms=2, engine_ms=5,
                       gap_ms=3, post_engine_ms=2, outside_worker_ms=1, end_ms=12, format_sha256="3"*64,
                       code=0, growth_refused=True, from_module=False, memory_bytes=320*1024**2,
                       copy_bytes=0, format_bytes=1, format_digest_ms=1, pdf_bytes=0, entries=0)
        item = dict(initial, kind="run", instance=2, sha256="9"*64, pdf_bytes=2, index=0, entries=3,
                    allocation_ms=1, proof_ms=0, extract_ms=1, memfs_ms=1, project_ms=1, digest_ms=1)
        data = dict(stops=[dict(reason="end", worker=1, start_ms=24, stopped_ms=25, end_ms=825)],
                    requests={"worker.js": 1, "engine.wasm": 1, "engine.js": 1}, loads=[dict(load, elapsed_ms=1)],
                    process_rss={}, rows=[initial, item])
        plan = [dict(kind="open"), dict(kind="run", project="b", index=0, revision="v", seed=True), dict(kind="end")]

        def verify():
            return workers.verify(data, {"engine.wasm": b"x", "engine.js": b""}, plan,
                                  {"v": dict(pdf_sha256="9"*64)}, 320, False)

        self.assertEqual(verify()["cold"]["n"], 1)
        self.assertIsNone(item["sampled_max_kib"])
        for change in (dict(worker=2), dict(sha256="0"*64), dict(pdf_bytes=0), dict(index=1),
                       dict(instance=1), dict(gap_ms=10), dict(entries=4), dict(format_sha256="f"*64)):
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                data["rows"][1] = dict(item, **change)
                verify()
        data["rows"].pop()
        with self.assertRaises(RuntimeError):
            verify()

    def test_unobserved_and_partial_samples_are_not_idle_memory(self):
        rss = {"config_ms": 500, "samples": [dict(ms=600, status="partial", rss_sum_kib=8),
                                              dict(ms=650, status="observed", rss_sum_kib=15)]}
        self.assertEqual(workers.sample(rss, 110, 200), [15])
        self.assertFalse(workers.sample(rss, 80, 110))
