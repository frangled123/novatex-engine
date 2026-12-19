# SPDX-License-Identifier: GPL-2.0-or-later
import unittest

from tools import preview_trials as study


class PreviewReceipts(unittest.TestCase):
    def test_readbacks_include_rejections_and_mutable_bytes(self):
        folder = study.held.BASE
        report = study.held.source.read(folder/"audit.json", study.AUDIT)
        summary = study.validate(report)
        self.assertEqual((summary["cases"]["accepted"], summary["cases"]["rejected"]), (72, 6))
        self.assertEqual(summary["independent"]["revisions"], 28)
        for row in summary.values():
            self.assertEqual(row["identical_clean"], row["revisions"])
        first = next(iter(report["independent"].values()))["launches"][0][0]
        first["validation"]["window_bytes"] = first["validation"]["compared_bytes"]+1
        with self.assertRaisesRegex(ValueError, "Window accounting"):
            study.validate(report)

    def test_output_survives_rejected_requests(self):
        folder = study.held.BASE
        preview = study.held.source.read(folder/"preview.json",
            "966729ca9235375eaff8841e68bb134d6dec6d797524d3586b4e4f9b64097756")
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
