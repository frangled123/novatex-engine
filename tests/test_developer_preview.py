# SPDX-License-Identifier: GPL-2.0-or-later
import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from tools import bench, novatex_cli as cli, package_preview as package


class PreviewInstall(unittest.TestCase):
    def test_first_pass_only_for_literal_article_and_inert_aux(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = root / "a.tex"
            aux = root / "a.aux"
            source = br"\documentclass{article}\begin{document}Station 13.\end{document}"
            entry.write_bytes(source)
            aux.write_bytes(b"\\relax \r\n\\gdef \\@abspage@last{1}\r\n")
            self.assertTrue(cli.ordinary_aux(root, entry, {aux.name: ""}))
            self.assertFalse(cli.ordinary_aux(root, entry, {aux.name: "", "a.toc": ""}))
            for extra in (br"\ref{x}", br"\directlua{}", b"^^5cinput", br"\label{y}", br"\today"):
                entry.write_bytes(source.replace(b"Station", extra))
                self.assertFalse(cli.ordinary_aux(root, entry, {aux.name: ""}))
            entry.write_bytes(source)
            aux.write_bytes(br"\relax \newlabel{a}{{1}{1}}")
            self.assertFalse(cli.ordinary_aux(root, entry, {aux.name: ""}))

    def test_rerun_wins_even_over_plain_source_or_unchanged_aux(self):
        for before in (None, {}):
            self.assertEqual(cli.pass_reason(bench, before, {}, "Rerun LaTeX", True), "rerun-requested")
        self.assertEqual(cli.pass_reason(bench, None, {}, "", False), "establish-aux")
        self.assertEqual(cli.pass_reason(bench, {"a": "old"}, {"a": "new"}, "", False), "aux-changed")
        self.assertEqual(cli.pass_reason(bench, {}, {}, "", False), "stable")

    def test_no_request_survives_deadline_or_cancellation(self):
        with self.assertRaisesRegex(RuntimeError, "deadline"):
            cli.check_request(0, None)
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            cli.check_request(float("inf"), Path(__file__))

    def test_deterministic_sources_and_license(self):
        data = package.archive()
        self.assertEqual(data, package.archive())
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            actual = set(bundle.namelist())
            manifest = json.loads(bundle.read("MANIFEST.json"))
            self.assertEqual(set(manifest), actual - {"MANIFEST.json"})
            self.assertTrue({"LICENSE", "NOTICE", "requirements-pdf.txt", "__main__.py"} <= actual)
            self.assertEqual(manifest, {name: bench.sha(bundle.read(name)) for name in manifest})
            self.assertTrue(all(not key.endswith((".exe", ".so", ".otf", ".fmt")) for key in actual))

    def test_only_unchanged_isolated_prefix_can_be_removed(self):
        with tempfile.TemporaryDirectory() as parent:
            prefix = Path(parent) / "install"
            package.manage("install", prefix)
            with self.assertRaises(FileExistsError):
                package.manage("install", prefix)
            extra = prefix / "user"
            extra.write_bytes(b"owned")
            with self.assertRaises(ValueError):
                package.manage("uninstall", prefix)
            self.assertEqual(extra.read_bytes(), b"owned")
            extra.unlink()
            target = prefix / package.PROGRAM
            target.write_bytes(b"another program")
            with self.assertRaises(ValueError):
                package.manage("uninstall", prefix)
            self.assertTrue(target.is_file())

    def test_reject_aux_resource_glyph_or_side_effect_drift(self):
        row = dict(pages=[], aux={}, glyphs=[], manifest={}, generated={}, warnings=[])
        for key in ("aux", "manifest", "glyphs", "generated", "warnings"):
            self.assertTrue(cli.compare(bench, row, {**row, key: "changed"}))

    def test_real_entry_records_images_and_order_without_altering_legacy_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "letter.log").write_text("")
            (root / "letter.fls").write_text("INPUT image.png\nINPUT other.png\nINPUT image.png\n")
            (root / "image.png").write_bytes(b"first")
            (root / "other.png").write_bytes(b"second")
            inventory = bench.measurements.tex_inputs
            self.assertEqual(inventory(root, jobname="letter")["files"], [])
            before = inventory(root, jobname="letter", all_recorded=True)
            self.assertEqual(before["recorder_order"], [0, 1, 0])
            (root / "image.png").write_bytes(b"replacement")
            self.assertNotEqual(before, inventory(root, jobname="letter", all_recorded=True))

    def test_different_input_file_not_hidden_by_same_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in ("local", "other"):
                (root / folder).mkdir()
                (root / folder / "same.sty").write_bytes(folder.encode())
            old = cli.snapshot(root, "lecture")
            self.assertEqual(len(old), 2)
            (root / "lecture.aux").write_bytes(b"unused")
            self.assertEqual(old, cli.snapshot(root, "lecture"))
            (root / "other/same.sty").write_bytes(b"new")
            self.assertNotEqual(old, cli.snapshot(root, "lecture"))
