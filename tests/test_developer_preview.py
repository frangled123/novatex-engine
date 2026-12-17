# SPDX-License-Identifier: GPL-2.0-or-later
import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from tools import bench, novatex_cli as cli, package_preview as package


class PreviewInstall(unittest.TestCase):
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
