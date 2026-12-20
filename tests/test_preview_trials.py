# SPDX-License-Identifier: GPL-2.0-or-later
import unittest

from tools import preview_trials as study


class PreviewReceipts(unittest.TestCase):
    def test_paired_interventions_keep_independent_histories(self):
        f = study.study.f
        cases = f.read(f.DATA/"round25/audit25.json", "audit", False)["cases"]
        for key, keys in study.SETS.items():
            data = study.held.source.read(study.held.BASE/(key+".json"), study.PINS[key])
            info = study.study.header(key, study.DIRECT, study.preview_engine.BINARY,
                                      policies=study.POLICIES, profile=study)
            study.study.check(data, key, cases, info, keys, study.POLICIES)
            data["validation"]["dependencies.py"] = "unreviewed"
            with self.assertRaises(ValueError):
                study.study.check(data, key, cases, info, keys, study.POLICIES)

    def test_readbacks_include_rejections_and_mutable_bytes(self):
        folder = study.held.BASE
        report = study.held.source.read(folder/"audit.json", study.AUDIT)
        summary = study.validate(report)
        self.assertEqual((summary["cases"]["accepted"], summary["cases"]["rejected"]), (72, 6))
        self.assertEqual(summary["independent"]["revisions"], 28)
        for row in summary.values():
            self.assertEqual(row["identical_clean"], row["revisions"])

    def test_launch_counters_after_digest_check(self):
        # Mutate the decoded launch, without reading the frozen file again.
        report = study.held.source.read(study.held.BASE/"audit.json", study.AUDIT)
        launch = next(s for c in report["independent"].values() for seq in c["launches"]
                      for s in seq if s["validation"].get("window_bytes", 0) > 0)
        original = launch["validation"]
        for field, value, reason in (("window_bytes", 1, "Window accounting"),
                                     ("window_bytes", original["compared_bytes"]+1, "Window accounting"),
                                     ("compare_ns", 10**13, "observer read clocks")):
            launch["validation"] = {**original, field: value}
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, reason):
                study.validate(report)

    def test_output_survives_rejected_requests(self):
        folder = study.held.BASE
        preview = study.held.source.read(folder/"preview.json",
            "966729ca9235375eaff8841e68bb134d6dec6d797524d3586b4e4f9b64097756")
        selected = study.held.source.read(folder/"selected.json",
            "e74282622e831aba408854fa16229305a648f32b81ebead5330a4c6c3abf3c54")
        self.assertEqual(list(preview), list(selected))
        for key, previous in preview.items():
            current = selected[key]
            if previous.get("mode") == "development":
                self.assertEqual(current["policy"], "ABauto25")
                for field in ("revision", "mode", "reference", "candidate", "pages", "clean_passes",
                              "retained_passes", "verified", "bytes", "warnings"):
                    self.assertEqual(current[field], previous[field])
                self.assertEqual([s["path"] for s in previous["passes"]], [s["path"] for s in current["passes"]])
        preview = selected
        for k in ("stale", "cancel", "error"):
            self.assertEqual(preview[k], {"status": "failed", "preserved": preview["external"]["sha256"]})
        for r in preview.values():
            if r.get("mode") == "development":
                self.assertEqual(r["candidate"], study.preview_engine.BINARY)
                self.assertEqual(r["retained_passes"], len(r["passes"]))
                self.assertGreater(r["clean_passes"], 0)
        self.assertEqual(preview["repaired"]["revision"], preview["external"]["revision"])
        self.assertEqual(preview["missing"]["mode"], "full-fallback")
        self.assertEqual(preview["full"]["mode"], "full")
        self.assertTrue(preview["unchanged"]["passes"])
        self.assertEqual(preview["seed"]["revision"], preview["unchanged"]["revision"])
        controls = study.held.source.read(folder/"controls.json",
            "0c2332bee9686b1c8b1f3dea636d965bb0892ee8ffbf73ee6061657c1a077fd8")
        a, b, again = controls["isolation"]
        self.assertEqual(a, again)
        self.assertNotEqual(a, b)
        for key in ("corrupt", "stale", "cancel", "timeout", "crash", "diagnostic"):
            self.assertGreater(controls[key], 0)
