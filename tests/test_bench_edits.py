# SPDX-License-Identifier: GPL-2.0-or-later
"""Controls for the cumulative edit trace, including a deliberately stale PDF."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import bench, bench_edits as edits


class EditControls(unittest.TestCase):
    def test_cumulative_revisions(self):
        snapshots = list(edits.history())
        self.assertEqual([step for step, _, _ in snapshots],
                         ["seed", "unchanged", "first", "middle", "last", "preamble", "external"])
        for (_, old, _), (step, new, changed) in zip(snapshots, snapshots[1:]):
            self.assertEqual(changed, [name for name in new if new[name] != old[name]])
            self.assertEqual(edits.identify(old) == edits.identify(new), step == "unchanged")
        final = snapshots[-1][1]
        self.assertIn(b"five herons", final["main.tex"])
        self.assertIn(b"nine herons", final["main.tex"])
        self.assertIn(b"sixty centimetres", final["tide.tex"])
        self.assertEqual(snapshots[-1][2], ["tide.tex"])
        self.assertEqual(snapshots[0][1], {n: (edits.FIXTURE / n).read_bytes() for n in final})
        self.assertNotIn("edits", bench.NAMES)

    def test_anchor_must_be_unique(self):
        with patch.object(edits, "EDITS", [("bad", "main.tex", b"herons", b"birds")]):
            with self.assertRaisesRegex(RuntimeError, "anchor"):
                list(edits.history())

    def test_stage_preserves_untouched_files_and_isolates_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            retained = root / "retained"
            for step, sources, changed in edits.history():
                folders = edits.stage(root, step, sources, changed)
                if step != "seed":
                    self.assertEqual((retained / "main.aux").read_bytes(), b"previous")
                    self.assertEqual(set(p.name for p in folders["clean"].iterdir()), set(sources))
                    for name in sources.keys() - set(changed):
                        self.assertEqual((retained / name).stat().st_mtime, 1000)
                for folder in folders.values():
                    self.assertEqual({n: (folder / n).read_bytes() for n in sources}, sources)
                for name in sources:
                    os.utime(retained / name, (1000, 1000))
                (retained / "main.aux").write_bytes(b"previous")
                (retained / "unlisted.data").write_bytes(b"retained only")

    def test_matching_wrong_references_still_fail(self):
        refs = edits.references(["Section 3 on page 2.", "", "3 Evening survey"],
                                r"\newlabel{sec:dusk}{{3}{2}{}{}{}}")
        self.assertEqual(refs["target"], [3, 3])
        row = dict(revision="abc", aux_before={}, passes=2, references=refs)
        self.assertEqual(edits.check_build(row, "abc", [3, 3]), [
            "sec:dusk printed [3, 2] expected [3, 3]",
            "sec:dusk label [3, 2] expected [3, 3]",
        ])
        row["references"] = edits.references(["Section ?? on page ??.", ""], "")
        self.assertEqual(len(edits.check_build(row, "abc", [2, 2])), 3)

    def test_silent_change_to_retained_aux_forces_rerun(self):
        def run(cmd, folder, samples=None):
            (folder / "main.log").write_text("OK")
            (folder / "main.pdf").write_bytes(b"new")
            (folder / "main.aux").write_text("new label")

        with tempfile.TemporaryDirectory() as tmp, patch.object(bench, "run", side_effect=run):
            folder = Path(tmp)
            (folder / "main.aux").write_text("old label")
            result = {}
            bench.compile_project("fake", folder, result, bench.auxiliary_state(folder))
            self.assertEqual(result["passes"], 2)
            self.assertEqual(result["aux"], bench.auxiliary_state(folder))

    def test_execution_failure_records_time_and_stops_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            output = out / "failed.json"
            args = ["bench_edits.py", "--output", str(output)]
            with patch.object(bench, "ROOT", Path(tmp)), patch.object(sys, "argv", args), \
                    patch.object(bench, "executable", return_value="fake"), \
                    patch.object(bench, "report_header", return_value={}), \
                    patch.object(bench, "run", side_effect=RuntimeError("failed\n" + tmp)), \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(edits.main(), 2)
                with self.assertRaises(SystemExit) as exc:
                    edits.main()
                self.assertEqual(exc.exception.code, 2)
            self.assertNotIn(tmp, output.read_text())
            trace = json.loads(output.read_text())["runs"][0]
            self.assertEqual(trace["steps"], [])
            seed = trace["seed"]
            row = seed["builds"]["retained"]
            self.assertEqual(row["error"], "failed")
            self.assertEqual(row["passes"], 1)
            self.assertEqual(row["passes_ms"], [row["first_pass_ms"]])
            self.assertTrue((out / seed["failure_dir"] / "input" / "main.tex").exists())


@unittest.skipUnless(all(shutil.which(name) for name in
                         ("lualatex", "pdfinfo", "pdftotext", "pdftoppm")), "need LuaLaTeX and Poppler")
class RealEdits(unittest.TestCase):
    def test_replay_detects_a_previous_pdf_with_current_aux(self):
        compile_project = bench.compile_project

        def stale_middle(engine, folder, result, previous):
            pdf = folder / "main.pdf"
            aux = folder / "main.aux"
            # At the transition to three pages, put back the previous complete
            # two-page PDF. The new source and correctly converged .aux stay put.
            stale = (previous and b"Midday crossing" in (folder / "main.tex").read_bytes()
                     and b"Midday crossing" not in aux.read_bytes())
            if stale:
                old_pdf = pdf.read_bytes()
            compile_project(engine, folder, result, previous)
            if stale:
                pdf.write_bytes(old_pdf)

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            output = out / "negative.json"
            args = ["bench_edits.py", "--dpi", "72", "--output", str(output)]
            with patch.object(bench, "ROOT", Path(tmp)), patch.object(sys, "argv", args), \
                    patch.object(bench, "compile_project", side_effect=stale_middle), \
                    redirect_stdout(io.StringIO()):
                self.assertEqual(edits.main(), 1)
            trace = json.loads(output.read_text())["runs"][0]
            prior = trace["seed"]["builds"]["retained"]
            self.assertEqual(len(trace["steps"]), 6)
            for i, item in enumerate(trace["steps"]):
                order = ["clean", "retained"] if i % 2 else ["retained", "clean"]
                self.assertEqual(item["order"], order)
                self.assertEqual(item["previous_revision"], prior["revision"])
                retained, clean = item["builds"]["retained"], item["builds"]["clean"]
                self.assertEqual(retained["aux_before"], prior["aux"])
                self.assertEqual(clean["aux_before"], {})
                for row in (retained, clean):
                    self.assertEqual(row["revision"], item["revision"])
                    self.assertEqual(row["passes"], len(row["passes_ms"]))
                    self.assertEqual(row["first_pass_ms"], row["passes_ms"][0])
                    self.assertEqual(row["rerun_ms"], round(sum(row["passes_ms"][1:]), 3))
                if item["step"] == "middle":
                    first = item["first_difference"]
                    self.assertEqual(first["page"], 1)
                    self.assertEqual(first["reference"]["char"], "3")
                    self.assertEqual(first["candidate"]["char"], "2")
                    self.assertIn("bbox_pt", first["reference"])
                    self.assertEqual(retained["aux"], clean["aux"])
                    for diff in ("page count", "p1 pixels", "p1 text", "p1 positions",
                                 "retained sec:dusk printed [2, 2] expected [3, 3]"):
                        self.assertIn(diff, item["failures"])
                    saved = out / item["failure_dir"]
                    self.assertEqual(bench.auxiliary_state(saved / "input"), prior["aux"])
                    for name in ("retained", "clean"):
                        self.assertTrue((saved / name / "main.pdf").is_file())
                else:
                    self.assertEqual(item["failures"], [])
                prior = retained


if __name__ == "__main__":
    unittest.main()
