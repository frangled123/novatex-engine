# SPDX-License-Identifier: GPL-2.0-or-later
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import stream_profile, stream_trials, verify_stream as stream
from tools.native_controls import clean_controls

CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")


class Profile(unittest.TestCase):
    frozen = stream_profile.source.DATA/"round30/profile.json"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"profile.json"

    def review(self, path, *flags):
        return subprocess.run([sys.executable, stream_profile.__file__, "review", path, *flags],
                              capture_output=True, text=True, timeout=60)

    def test_review_binds_file_but_new_timings_are_reviewable(self):
        original = self.review(self.frozen)
        self.assertEqual(original.returncode, 0, original.stderr)
        report = json.loads(original.stdout)
        self.assertEqual(report["total"]["before_first_ship"], 24898)
        data = json.loads(self.frozen.read_bytes())
        case = data["cases"]["logbook"]
        case["warmup_changes"] = []
        case["pdf"] = "a"*64
        case["pc"][0]["cpu_ns"] += 17
        lua = case["lua"][0]
        lua["phases"][0] += 12
        lua["total"] += 12
        self.path.write_text(json.dumps(data))
        frozen = self.review(self.path)
        self.assertNotEqual(frozen.returncode, 0)
        self.assertIn("Frozen profile digest mismatch", frozen.stderr)
        self.assertFalse(frozen.stdout)
        trial = self.review(self.path, "--trial")
        self.assertEqual(trial.returncode, 0, trial.stderr)
        result = json.loads(trial.stdout)["total"]
        self.assertEqual(result["all"], 37745)
        self.assertEqual(result["luaotfload_ns"], report["total"]["luaotfload_ns"]+12)
        self.assertEqual(result["luaotfload_ns"], sum(result.get(k, 0) for k in stream_profile.trace.PHASES))
        lua["phases"][1] += lua["phases"][0]+1
        lua["phases"][0] = -1
        self.path.write_text(json.dumps(data))
        failed = self.review(self.path, "--trial")
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("Invalid Lua phases", failed.stderr)
        self.assertFalse(failed.stdout)

    def test_review_faults_fail_independently_of_file_digest_and_before_resume(self):
        for fault in ("balanced", "cpu", "swap", "missing", "stock", "foreign", "sampler",
                      "duplicate", "pc", "lua", "pdf"):
            data = json.loads(self.frozen.read_bytes())
            cases = data["cases"]
            case = cases["logbook"]
            if fault == "balanced":
                phases = case["lua"][0]["phases"]
                phases[1] += phases[0]+1
                phases[0] = -1
            elif fault == "cpu":
                case["pc"][0]["cpu_ns"] = -1
            elif fault == "swap":
                cases["logbook"], cases["tide"] = cases["tide"], case
            elif fault == "missing":
                del data["stock"], data["format"], case["revision"], case["pdf"]
            elif fault == "stock":
                data["stock"] = "0"*64
            elif fault == "foreign":
                cases["foreign"] = cases.pop("routes")
            elif fault == "sampler":
                data["sampler"] = data["lua"]
            elif fault == "duplicate":
                cases["tide"]["lua"][0] = case["lua"][0]
            else:
                # Same pass count. Neither a length check nor a duplicate check suffices.
                a, b = cases["routes"], cases["tide"]
                a[fault], b[fault] = b[fault], a[fault]
            self.path.write_text(json.dumps(data))
            for trial in (False, True):
                with self.subTest(fault=fault, trial=trial), self.assertRaises(ValueError):
                    stream_profile.review(self.path, trial=trial)
            data["cases"] = {k: v for k, v in cases.items() if k in stream_profile.PANEL[:6] or k == "foreign"}
            self.path.write_text(json.dumps(data))
            with self.subTest(prefix=fault), patch.object(stream_profile.pc.old.native, "destination") as create:
                with self.assertRaises(ValueError):
                    stream_profile.run(SimpleNamespace(prefix=self.path, output=self.path.parent))
                create.assert_not_called()

    def test_only_complete_valid_prefix_rows_are_reusable(self):
        data = json.loads(self.frozen.read_bytes())
        data["cases"] = dict(list(data["cases"].items())[:6])
        self.assertTrue(all("warmup_changes" not in c for c in data["cases"].values()))
        self.path.write_text(json.dumps(data))
        self.assertEqual(stream_profile.read_prefix(self.path), data["cases"])
        with self.assertRaises(ValueError):
            stream_profile.summarize(data)
        self.path.write_text('{"cases":{},'+json.dumps(data)[1:])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            stream_profile.read_prefix(self.path)
        data["cases"]["test-microtype"]["lua"].pop()
        self.path.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            stream_profile.read_prefix(self.path)

    def test_failed_last_trace_cannot_replace_last_good_prefix(self):
        data = json.loads(self.frozen.read_bytes())
        last = data["cases"].pop("test1")
        stream_profile.save_profile(self.path.parent, data, partial=True)
        saved = self.path.read_bytes()
        with self.assertRaises(ValueError):
            stream_profile.save_profile(self.path.parent, data)
        data["cases"]["test1"] = last
        last["pc"][-1]["cpu_ns"] = 0
        with self.assertRaises(ValueError):
            stream_profile.save_profile(self.path.parent, data)
        self.assertEqual(saved, self.path.read_bytes())

    def test_trace_shapes_and_registered_first_revision(self):
        data = json.loads(self.frozen.read_bytes())
        case = data["cases"]["active"]
        pc, lua = case["pc"][0], case["lua"][0]
        for record, field, invalid in (
            (data, "format", data["stock"]), (data, "trees", data["trees"][::-1]), (data, "lua", data["sampler"]),
            (case, "revision", data["stock"]), (case, "pages", True), (case, "pdf", "0"*64),
            (case, "warmup_changes", ["visual"]), (pc, "format_ns", 0), (pc, "lookups", 1.0),
            (pc, "pre", {"not-in-total": pc["first_page"]}), (pc, "total", []),
            (lua, "total", lua["total"]+1), (lua, "phases", lua["phases"]+[0]),
            (lua, "views", lua["views"][:-1]+[lua["total"]]), (lua, "paths", [-1]+lua["paths"][1:]),
            (lua, "counts", dict(lua["counts"], main=True)), (lua, "structure", data["stock"]),
        ):
            original, record[field] = record[field], invalid
            with self.subTest(field=field), self.assertRaises(ValueError):
                stream_profile.summarize(data)
            record[field] = original
        for field in ("revision", "pdf", "warmup_changes"):
            original = case.pop(field)
            with self.subTest(missing=field), self.assertRaises(ValueError):
                stream_profile.summarize(data)
            case[field] = original
        case["passes"] -= 1
        case["pc"].pop()
        case["lua"].pop()
        with self.assertRaises(ValueError):
            stream_profile.summarize(data)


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
