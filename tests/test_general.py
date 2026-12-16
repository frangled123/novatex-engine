# SPDX-License-Identifier: GPL-2.0-or-later
from pathlib import Path
import random
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import review_corpus as corpus, review_general as general, review_writes


class GeneralReviewTests(unittest.TestCase):
    def test_freeze_precedes_any_success_filter(self):
        manifest = corpus.register()
        projects = manifest["projects"]
        rng = random.Random(manifest["seed"])
        self.assertEqual(len({p["id"] for p in projects}), 10)
        self.assertEqual(sum(p["group"] == "holdout" for p in projects), 4)
        for project in projects:
            edits = list(project["anchors"])
            rng.shuffle(edits)
            steps = project["steps"]
            self.assertEqual([s["edit"] for s in steps], ["first", *edits, "undo"])
            self.assertEqual(steps[-1]["sha256"], steps[-3]["sha256"])
            self.assertEqual(len({s["sha256"] for s in steps}), 4)
            for step in steps:
                modes = list(corpus.MODES)
                rng.shuffle(modes)
                self.assertEqual(step["order"], modes)
            if project["origin"] == "repo" and project["group"] == "study":
                versions = corpus.histories(project, None, None)
                self.assertEqual(versions[-1][1], versions[-3][1])

    def test_tampered_source_and_plan_stop_before_launch(self):
        p = corpus.register()["projects"][0]
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            src = root / next(iter(p["inputs"]))
            src.parent.mkdir(parents=True)
            src.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "Unreviewed"):
                corpus.histories(p, root, root)
            with patch.object(corpus, "PLAN", src), self.assertRaisesRegex(ValueError, "freeze"):
                corpus.register()

    def test_edits_use_original_bytes(self):
        source = {"x.tex": "湖 ab ab".encode()}
        result = corpus.amend(source, [["x.tex", 0, 3, "lake"], ["x.tex", 7, 2, "west"]])
        self.assertEqual(result, {"x.tex": b"lake ab west"})
        self.assertEqual(source, {"x.tex": "湖 ab ab".encode()})
        with self.assertRaises(ValueError):
            corpus.amend(source, [["x.tex", 0, 5, "lake"], ["x.tex", 4, 1, "z"]])

    def test_sample_boundaries_are_not_correctness_oracles(self):
        with tempfile.TemporaryDirectory() as tmp:
            for case, versions in corpus.variants():
                root = Path(tmp) / case["id"]
                for files in versions:
                    general.stage(root, files, False)
                    paths = {Path(k): corpus.checksum(v) for k, v in files.items()}
                    actual = corpus.novatex_state.admitted(root, Path(case["entry"]), paths, layout={})
                    self.assertEqual(bool(actual), case["id"] in ("base", "entry"))

    def test_failed_hit_and_second_pass_do_not_count(self):
        self.assertEqual(general.decision("snap", dict(decision="full", events=["full", "line"]), False),
                         "fallback")
        self.assertEqual(general.decision("snap", dict(decision="preamble", differences=["p2 glyphs"]), False),
                         "wrong")
        self.assertEqual(general.decision("preview", dict(engine_session=dict(decision="fallback")), False),
                         "fallback")
        self.assertEqual(general.decision("preview", dict(engine_session=dict(decision="hit")), False), "hit")
        self.assertEqual(general.decision("snap", dict(decision="result"), False), "unexpected")

    def test_font_preparation_cannot_hide_a_changed_reference(self):
        proof = dict(pdf_sha256="pdf", pages=["same"], generated={"aux": "ok"})
        original = (proof, b"data", "fresh", ({"x.pdf": 1}, 1))
        general.check_warmup(original, (proof, b"data", "cached", original[3]))
        for change in (dict(pages=["different"]), dict(generated={})):
            with self.assertRaises(RuntimeError):
                general.check_warmup(original, (proof | change, *original[1:]))
        with self.assertRaises(RuntimeError):
            general.check_warmup(original, (proof, b"different", *original[2:]))

    def test_nonstandard_position_records_must_stabilize(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            records = iter([b"left", b"right", b"right", b"right"])

            def invoke(argv):
                self.assertEqual(argv[-1], "x.tex")
                (folder / "x.log").write_text("New positions")
                (folder / "x.aux").write_bytes(next(records))
                return b""

            for expected in (3, 1):
                row = {"ms": 0}
                general.original("engine", folder, "x.tex", "retained", row, invoke, control=False)
                self.assertEqual(row["passes"], expected)

    def test_incomplete_histories_remain_in_denominator(self):
        modes = ("clean", *corpus.MODES)
        projects = [dict(id=k, steps=[{}, {}, {}]) for k in ("one", "missing")]
        item = dict(close_ms={"snap": 17}, rows=[
            dict(order=modes, builds={m: dict(ms=10, outcome=status if m == "snap" else "ok") for m in modes})
            for status in ("cold", "hit", "wrong")])
        general.totals(item)
        self.assertEqual(item["totals"]["snap"]["spent_ms"], 47)
        self.assertIsNone(item["totals"]["snap"]["total_ms"])
        with self.assertRaises(RuntimeError):
            general.population(projects, {"one": item})
        report = general.population(projects, {"one": item, "missing": dict(unavailable="changed")})["snap"]
        self.assertEqual((report["hits"], report["edits"], report["complete"]), (1, 4, 0))
        self.assertEqual(report["outcomes"]["unavailable"], 3)
        self.assertIsNone(report["mean_total_ms"])

    def test_lost_or_duplicated_write_is_a_failure_even_with_equal_final_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = dict(generated={}, passes=1, write_closes={})
            general.markers(missing, Path(tmp), "snap", 0)
            self.assertFalse(missing["writes_ok"])
            for value in (b"PB", b"B", b"PBPP", b"BP"):
                row = dict(generated={}, passes=1, write_closes={"audit.events": len(value)})
                (Path(tmp) / "audit.events").write_bytes(b"PB" + value)
                general.markers(row, Path(tmp), "snap", 2)
                self.assertEqual(row["writes_ok"], value == b"PB")
            row["write_closes"]["audit.events"] = 1
            (Path(tmp) / "audit.events").write_bytes(b"PB")
            general.markers(row, Path(tmp), "snap", 0)
            self.assertFalse(row["writes_ok"])

    def test_outputs_count_both_strict_deliveries(self):
        stage = dict(write_closes={"x.tex": 1, "x.pdf": 2, "x.aux": 2})
        row = dict(deliveries=[stage, stage], generated={"x.aux": "hash"}, passes=4)
        row["outputs"] = general.output_counts(row, "x.pdf")
        self.assertEqual(row["outputs"], {"x.pdf": 4, "x.aux": 4})
        ref = ({"x.pdf": 1, "x.aux": 1}, 1)
        self.assertFalse(general.changed_writes(ref, row))
        row["outputs"]["x.aux"] += 1
        self.assertEqual(general.changed_writes(ref, row), ["x.aux"])

    @unittest.skipUnless(sys.platform == "linux", "Linux inotify observer")
    def test_private_directory_observer_counts_repeated_overwrites(self):
        def build(bench, engine, root, files, entry, folder, deadline):
            folder.mkdir()
            for _ in range(2):
                (folder / "note.out").write_bytes(b"unchanged")
            return 42

        with tempfile.TemporaryDirectory() as tmp:
            app = {"build": build}
            observe = review_writes.inspect(app)
            mkdir = Path.mkdir
            self.assertEqual(app["build"](None, None, None, None, None, Path(tmp) / "private", 42), 42)
            self.assertIs(mkdir, Path.mkdir)
            self.assertEqual(observe(), [dict(stage="private", write_closes={"note.out": 2})])
            self.assertEqual(observe(), [])
