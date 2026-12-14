# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise isolated source copies and stale reports without touching the checkout."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import check_release as review, review_sources as sources


class SourceControls(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = list(review.projects())

    def test_copied_checkout_and_mid_review_changes(self):
        blobs = sources.tracked(review.native.ROOT, "HEAD")
        for key in blobs:
            path = self.root / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((review.native.ROOT / key).read_bytes())
        for name in ("out/example.tex", ".venv/example.tex", "tools/__pycache__/module.pyc"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        with patch.object(sources, "tracked", return_value=blobs):
            initial = sources.snapshot(self.root)
            cases = self.root / "benchmarks/cases"
            extra = cases / "untracked-review-probe.tex"
            extra.write_bytes(b"extra")
            with self.assertRaisesRegex(ValueError, "source set"):
                sources.snapshot(self.root)
            extra.unlink()
            for key in ("benchmarks/cases/core.tex", "benchmarks/workloads/sources.bib",
                        "benchmarks/edits/tide.tex", *sources.embedded(initial)):
                with self.subTest(key=key):
                    file = self.root / key
                    file.rename(extra)
                    with self.assertRaisesRegex(ValueError, "source set"):
                        sources.snapshot(self.root)
                    extra.unlink()
                    with self.assertRaisesRegex(ValueError, "source set"):
                        sources.snapshot(self.root)
                    file.write_bytes(initial[key] + b"%changed")
                    with self.assertRaisesRegex(ValueError, "Changed source"):
                        sources.snapshot(self.root)
                    file.write_bytes(initial[key])
            self.assertEqual(sources.snapshot(self.root), initial)

    def test_embedded_inventory_is_complete_and_pinned(self):
        data = sources.snapshot(review.native.ROOT)
        embedded = sources.embedded(data)
        recipe = review.release_inputs.recipe_inputs(review.native.ROOT)
        self.assertEqual({k: v for k, v in recipe.items() if k.endswith(".tex")}, embedded)
        self.assertIn("benchmarks/history/body.tex", embedded)
        self.assertIn("benchmarks/session/main.tex", embedded)
        for name in embedded:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "embedded"):
                sources.embedded({key: value for key, value in data.items() if key != name})
        for macro in (b"include_str!", b"include_bytes!"):
            with self.assertRaisesRegex(ValueError, "embedded"):
                sources.embedded({**data, "engine/session.rs": data["engine/session.rs"].replace(macro, b"")})

    def test_stale_selection_or_case_hash(self):
        data = sources.snapshot(review.native.ROOT)
        for names in (review.bench.NAMES[:-1], review.bench.NAMES + ["extra"]):
            with patch.dict(review.bench.SUITES, all=names), self.assertRaisesRegex(ValueError, "selection"):
                list(sources.projects(data))
        rows = [{"case": case, "failures": [], "source_sha256": "stale"} for case in review.bench.NAMES]
        for cases in (rows, rows[:-1], rows[::-1], rows + rows[:1]):
            with self.assertRaisesRegex(ValueError, "Stale case|Incomplete cases"):
                sources.check_report({"cases": cases}, "all", self.plan)

    def test_bibliography_swap_even_with_new_manifest_digest(self):
        files = next(data for name, data, _ in self.plan if name == "bibliography")
        hashes = review.edits.identify(files)["source_sha256"]
        for observed in (hashes, {**hashes, "sources.bib": "old"}, {"main.tex": hashes["main.tex"]}):
            manifest = {"files": [dict(scope="project", name=k, sha256=v) for k, v in observed.items()]}
            key = review.bench.measurements.digest(manifest)
            if observed == hashes:
                sources.check_sample({"manifest_sha256": key}, {key: manifest}, hashes)
            else:
                with self.assertRaisesRegex(ValueError, "Stale recorded"):
                    sources.check_sample({"manifest_sha256": key}, {key: manifest}, hashes)

    def test_missing_trace_and_wrong_seed_revision(self):
        report = {"only": None, "warmups": [], "runs": []}
        with self.assertRaisesRegex(ValueError, "Missing full"):
            sources.check_report(report, "edits", self.plan)
        name, data, changed = self.plan[-7]
        seed = dict(step=name, changed_files=changed, failures=[], **review.edits.identify(data))
        report["runs"].append({"seed": seed, "steps": []})
        seed["revision"] = "old"
        with self.assertRaisesRegex(ValueError, "Stale edit"):
            sources.check_report(report, "edits", self.plan)
        seed.update(review.edits.identify(data), builds={"retained": {"revision": "old"}})
        with self.assertRaisesRegex(ValueError, "Wrong build revision"):
            sources.check_report(report, "edits", self.plan)
