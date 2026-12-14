# SPDX-License-Identifier: GPL-2.0-or-later

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import check_font_seed as fonts


class FontSeed(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / "source"
        self.cache.mkdir()
        self.data = self.cache / "font.luc"
        self.data.write_bytes(b"copy")
        self.font = self.root / "fonts/a.otf"
        self.font.parent.mkdir()
        self.font.write_bytes(b"font")
        self.dest = self.root / "empty"
        self.dest.mkdir()
        self.seed = fonts.Seed(self.cache, {self.font: fonts.native.sha(self.font)}, "context")

    def test_disabled_context_and_cache_corruption(self):
        self.assertEqual(self.seed.restore(self.dest, "context"), "disabled")
        self.assertEqual(self.seed.restore(self.dest, "another", True), "context-changed")
        self.data.write_bytes(b"forged")
        self.assertEqual(self.seed.restore(self.dest, "context", True), "cache-changed")
        self.assertFalse(list(self.dest.iterdir()))

    def test_substituted_or_new_font(self):
        other = self.font.with_name("extra.otf")
        other.touch()
        self.assertEqual(self.seed.restore(self.dest, "context", True), "dependency-changed")
        other.unlink()
        self.font.write_bytes(b"edit")
        self.assertEqual(self.seed.restore(self.dest, "context", True), "dependency-changed")
        self.assertFalse(list(self.dest.iterdir()))

    def test_private_copy_cannot_write_back(self):
        self.assertEqual(self.seed.restore(self.dest, "context", True), "hit")
        copy = self.dest / self.data.name
        self.assertFalse(copy.samefile(self.data))
        copy.write_bytes(b"changed")
        self.assertEqual(self.data.read_bytes(), b"copy")
        with self.assertRaisesRegex(ValueError, "empty cache"):
            self.seed.restore(self.dest, "context", True)

    def test_windows_publishes_to_an_absent_path(self):
        rename = Path.rename

        def publish(staged, dest):
            self.assertFalse(dest.exists())
            self.assertEqual((staged / self.data.name).read_bytes(), b"copy")
            return rename(staged, dest)

        with patch.object(fonts.sys, "platform", "win32"), patch.object(Path, "rename", publish), \
                patch.object(Path, "replace", side_effect=PermissionError):
            self.assertEqual(self.seed.restore(self.dest, "context", True), "hit")
        self.assertEqual((self.dest / self.data.name).read_bytes(), b"copy")

    def test_windows_failed_publish_restores_empty_cache(self):
        with patch.object(fonts.sys, "platform", "win32"), \
                patch.object(Path, "rename", side_effect=PermissionError):
            self.assertEqual(self.seed.restore(self.dest, "context", True), "unavailable")
        self.assertTrue(self.dest.is_dir())
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(self.data.read_bytes(), b"copy")

    def test_corruption_during_copy_does_not_publish(self):
        def corrupt(src, dest, **options):
            dest.mkdir()
            (dest / "font.luc").write_bytes(b"damaged")
        with patch.object(fonts.shutil, "copytree", side_effect=corrupt):
            self.assertEqual(self.seed.restore(self.dest, "context", True), "copy-changed")
        self.assertFalse(list(self.dest.iterdir()))
