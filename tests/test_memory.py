# SPDX-License-Identifier: GPL-2.0-or-later
import unittest
from unittest.mock import patch

from tools import browser_host, build_wasm, check_memory, check_wasm, live_rss


class Modules(unittest.TestCase):
    def test_instances_reset_only_on_worker_replacement(self):
        first = dict(kind="first", worker=1, instance=1, from_module=True)
        edit = dict(first, kind="edit", instance=2)
        cancel = dict(kind="cancel", worker=1)
        restart = dict(first, kind="repaired", worker=2)
        load = dict(compilations=1, module_ms=0.2)
        data = dict(loads=[load, load], rows=[first, edit, cancel, restart], process_rss={})
        check_wasm.check_instances(data, True)
        for fault in (dict(edit, instance=1), dict(edit, from_module=False), dict(edit, worker=2)):
            with self.assertRaises(RuntimeError):
                check_wasm.check_instances(dict(data, rows=[first, fault, cancel, restart]), True)
        for fault in (dict(load, compilations=2), dict(load, module_ms=-1), dict(load, module_ms=None)):
            with self.assertRaises(RuntimeError):
                check_wasm.check_instances(dict(data, loads=[load, fault]), True)
        with self.assertRaises(RuntimeError):
            check_wasm.check_instances(data, False)

    def test_missing_sample_does_not_become_memory_limit(self):
        first = dict(kind="first", worker=1, instance=1, from_module=False,
                     elapsed_ms=90, end_ms=100, memory_bytes=67108864)
        second = dict(first, kind="edit", end_ms=200, instance=2)
        data = dict(loads=[dict(compilations=0, module_ms=None)], rows=[first, second],
                    process_rss=dict(config_ms=500, samples=[dict(ms=650, rss_sum_kib=83000)]))
        check_wasm.check_instances(data, False)
        self.assertIsNone(first["sampled_rss_sum_max_kib"])
        self.assertEqual(second["sampled_rss_sum_max_kib"], 83000)


class Memory(unittest.TestCase):
    def test_sample_specific_tree_and_drop_reparented_child(self):
        with patch.object(live_rss.sys, "platform", "linux"), \
                patch.object(live_rss, "status", side_effect={2: (1, 10, 11), 3: (2, 40, 44),
                                                             4: (8, 70, 71)}.__getitem__), \
                patch.object(live_rss, "children", side_effect=lambda pid: [3, 4] if pid == 2 else []):
            result = live_rss.tree(2)
        self.assertEqual(result["rss_sum_kib"], 50)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["descendants"][0]["hwm_kib"], 44)

    def test_missing_children_file_uses_only_related_pids(self):
        with patch.object(live_rss.sys, "platform", "linux"), \
                patch.object(live_rss, "status", side_effect={2: (1, 10, 11), 3: (2, 40, 44)}.__getitem__), \
                patch.object(live_rss, "children", return_value=None), \
                patch.object(live_rss.subprocess, "check_output", return_value="3 2\n9 1\n"):
            result = live_rss.tree(2)
            self.assertEqual(result["enumeration"], "ps")
            self.assertEqual(result["status"], "observed")
            self.assertEqual(result["rss_sum_kib"], 50)
            with patch.object(live_rss, "parents", side_effect=OSError):
                self.assertEqual(live_rss.tree(2)["status"], "partial")

    def test_unsupported_platform_never_probes_procfs(self):
        with patch.object(live_rss, "status", side_effect=AssertionError), \
                patch.object(live_rss.sys, "platform", "darwin"):
            self.assertEqual(live_rss.tree(1), dict(status="unsupported"))
        self.assertIsNone(live_rss.Monitor().report()["sampled_max_rss_sum_kib"])

    def test_missing_idle_observation_is_not_zero(self):
        builds = {name: dict(peak_rss_kib=100, decision="hit") for name in ("clean", "retained", "session")}
        report = dict(seed=dict(builds=builds), edits=[dict(step="x", builds=builds)],
                      idle=[dict(step="ready", status="observed", processes=2, rss_sum_kib=20),
                            dict(step="x", status="retired")])
        self.assertIsNone(check_memory.inspect(report, 1)["idle_delta_kib"])
        builds["session"]["decision"] = "fallback"
        with self.assertRaisesRegex(ValueError, "live revision"):
            check_memory.inspect(report, 1)

    def test_only_explicit_worker_oom_retries_and_requires_a_full_pass(self):
        with self.assertRaises(browser_host.WorkerOOM):
            browser_host.check_error("firefox", dict(error="Aborted(OOM)", stack="abortOnCannotGrowMemory"))
        for reason in ("Aborted(OOM)", "Worker timeout", "bad PDF"):
            with self.assertRaises(RuntimeError) as failure:
                browser_host.check_error("firefox", dict(error=reason))
            self.assertNotIsInstance(failure.exception, browser_host.WorkerOOM)
        lower = dict(status="oom")
        control = dict(status="failed")
        report = dict(compact=dict(browsers=dict(firefox=lower)), survey=dict(browsers=dict(firefox=control)))
        with self.assertRaisesRegex(RuntimeError, "Missing OOM"):
            check_wasm.verify_recovery(report)
        self.assertNotIn("recovered", lower)
        control["status"] = "passed"
        check_wasm.verify_recovery(report)
        self.assertTrue(lower["recovered"])

    def test_compact_is_a_separate_link(self):
        article = build_wasm.recipe("x86_64-linux-gnu", 2)[-1]
        self.assertIn("335544320", " ".join(build_wasm.survey_link(article, 320)))
        self.assertIn("201326592", " ".join(article))
        with self.assertRaises(ValueError):
            build_wasm.survey_link(article, 640)
