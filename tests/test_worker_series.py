# SPDX-License-Identifier: GPL-2.0-or-later
import unittest

from tools import bench_workers as workers


class WorkerSeries(unittest.TestCase):
    def test_review_trace_is_one_worker_and_has_twenty_undo_redo_groups(self):
        schedule = list(workers.safari_plan())
        edits = [s for s in schedule if s["kind"] == "run"]
        self.assertEqual(len(schedule), 103)
        self.assertEqual(edits[0]["level"], 64)
        for i in range(20):
            a, b, c = [11 + (37*n) % 79 for n in range(3*i, 3*i+3)]
            self.assertEqual([e["level"] for e in edits[1+i*5:6+i*5]], [a, b, c, b, c])
        self.assertEqual([e["index"] for e in edits], list(range(101)))

    def test_rotation_waits_for_four_runs_and_rechecks_gap(self):
        events = list(workers.safari_plan(9))
        observed = [dict(kind="run", gap_ms=g) for g in (3, 4, 500, 4, 500, 500, 1, 0, 500, 2)]
        expanded = list(workers.adaptive_plan(events, observed, 500))
        self.assertEqual([expanded[i+2]["index"] for i, t in enumerate(expanded) if t["kind"] == "slow"],
                         [5, 9])
        with self.assertRaises(RuntimeError):
            list(workers.adaptive_plan(events, observed[:-1], 500))

    def test_no_time_can_disappear_at_worker_or_digest_boundaries(self):
        row = dict(sent=100, enter=105, post=125, queue_ms=5, reply_ms=2, handler_ms=20, elapsed_ms=27,
                   request_ms=67, checked_ms=91, digest_ms=3, format_digest_ms=4,
                   digest_submit_ms=1, digest_resume_ms=3)
        workers.verify_clock(row, 24)
        for key in row:
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                workers.verify_clock(dict(row, **{key: row[key] + 100}), 24)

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
        item.update(sent=100, enter=100, post=111, queue_ms=0, reply_ms=1, handler_ms=11,
                    digest_submit_ms=0, digest_resume_ms=1, request_ms=26, checked_ms=26)
        plan = [dict(kind="open"), dict(kind="run", project="b", index=0, revision="v", seed=True), dict(kind="end")]

        def verify():
            return workers.verify(data, {"engine.wasm": b"x", "engine.js": b""}, plan,
                                  {"v": dict(pdf_sha256="9"*64)}, 320, False)

        self.assertEqual(verify()["cold"]["n"], 1)
        self.assertIsNone(item["sampled_max_kib"])
        load["formatKey"] = "7"*64
        data["loads"][0].update(load)
        initial.update(format_decision="restored", format_key=load["formatKey"])
        with self.assertRaises(RuntimeError):
            workers.verify(data, {"engine.wasm": b"x", "engine.js": b""}, plan,
                           {"v": dict(pdf_sha256="9"*64)}, 320, False, formats=True)
        initial.update(format_decision="fresh", format_key="0"*64)
        with self.assertRaises(RuntimeError):
            workers.verify(data, {"engine.wasm": b"x", "engine.js": b""}, plan,
                           {"v": dict(pdf_sha256="9"*64)}, 320, False, formats=True)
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
