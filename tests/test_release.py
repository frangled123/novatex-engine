# SPDX-License-Identifier: GPL-2.0-or-later
"""Fail closed on substituted sources, stale verification and non-ID PDF changes."""

import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from tools import build_twins as native, check_release as review, release_inputs as inputs


class ReleaseControls(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_recipe_and_default_are_reviewed_separately(self):
        sums = inputs.recipe_inputs(native.ROOT)
        self.assertEqual(len([p for p in sums if p.startswith("patches/")]), 12)
        self.assertIn("patches/0012-v2.patch", sums)
        self.assertIn("patches/0011-lpeg-span.patch", sums)
        self.assertIn("patches/0010-fmt-restore.patch", sums)
        self.assertEqual(json.loads(native.PIN.read_text())["patches"], [])
        self.assertIn("texk/web2c/luatexdir/luatex.h",
                      inputs.read_sums(native.ROOT / "release/notices.sha256"))

    def test_checksums_cannot_repeat_or_leave_the_tree(self):
        path = self.root / "sums"
        for names in ([], ["."], ["../out"], ["/other"], ["file", "file"], ["a//b"], ["C:/file"]):
            path.write_text("".join("a" * 64 + "  " + name + "\n" for name in names))
            with self.subTest(names=names), self.assertRaises(ValueError):
                inputs.read_sums(path)

    def test_modified_extra_and_missing_distribution_files(self):
        source = self.root / "source"
        source.mkdir()
        archive = self.root / "source.tar.gz"
        with tarfile.open(archive, "w:gz") as stream:
            entry = tarfile.TarInfo("tree/COPYING")
            entry.size = 4
            stream.addfile(entry, io.BytesIO(b"read"))
        notice = source / "COPYING"
        notice.write_bytes(b"read")
        sums = {"COPYING": native.sha(notice)}
        self.assertEqual(inputs.compare_source(archive, source, sums), 1)
        for bad in ({"COPYING": "0" * 64}, {"other": sums["COPYING"]}):
            with self.assertRaisesRegex(ValueError, "notice"):
                inputs.compare_source(archive, source, bad)
        extra = source / "experiment.c"
        extra.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "Unexpected upstream"):
            inputs.compare_source(archive, source, sums)
        extra.unlink()
        notice.write_bytes(b"edit")
        with self.assertRaisesRegex(ValueError, "Changed upstream"):
            inputs.compare_source(archive, source, sums)
        notice.unlink()
        with self.assertRaisesRegex(ValueError, "Missing"):
            inputs.compare_source(archive, source, sums)

    def test_patch_inventory_rejects_an_extra_patch(self):
        sums = inputs.recipe_inputs(native.ROOT)
        sums["patches/9999-other.patch"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "patch family"):
            inputs.experiments(self.root, sums)

    def test_only_two_predicted_identifier_values_may_differ(self):
        def pdf(path, body=b"ink"):
            digest = hashlib.md5(b"20250101T000000Z" + os.fsencode(path), usedforsecurity=False)
            value = digest.hexdigest().upper().encode()
            path.write_bytes(body + b"/ID [ <" + value + b"> <" + value + b"> ]")
            return review.pdf_body(path)

        a, b = self.root / "a.pdf", self.root / "b.pdf"
        original = pdf(a)
        self.assertEqual(original, pdf(b))
        self.assertNotEqual(native.sha(a), native.sha(b))
        self.assertNotEqual(original, pdf(b, b"other ink"))
        for forged in (a.read_bytes(), b.read_bytes() * 2, b"missing", b.read_bytes()[:-4]):
            b.write_bytes(forged)
            with self.assertRaisesRegex(ValueError, "trailer"):
                review.pdf_body(b)

    def test_wrong_location_and_changed_format_must_fail(self):
        fmt = self.root / "lualatex.fmt"
        fmt.write_bytes(b"old")
        sha = native.sha(fmt)
        (self.root / "main.log").write_bytes(b"")
        (self.root / "main.fls").write_text("INPUT lualatex.fmt\n")
        review.inputs(self.root, fmt, sha)
        with self.assertRaisesRegex(ValueError, "Wrong format"):
            review.inputs(self.root, self.root / "other.fmt", sha)
        fmt.write_bytes(b"new")
        with self.assertRaisesRegex(ValueError, "Format changed"):
            review.inputs(self.root, fmt, sha)

    def test_wrong_recipe_and_unexplained_binary_difference(self):
        record = dict(builder_sha256=native.sha(Path(native.__file__)), recipe=native.recipe(3),
                      format_args=list(native.FORMAT_ARGS),
                      binaries=dict(reference=dict(sha256="a"), candidate=dict(sha256="b")))
        with patch.object(review.check_twins, "verify_install", return_value=({}, record)):
            with self.assertRaisesRegex(ValueError, "binaries differ"):
                review.verify_baseline(self.root, self.root)
            record["recipe"][0].append("CFLAGS=-O3")
            with self.assertRaisesRegex(ValueError, "commands"):
                review.verify_baseline(self.root, self.root)

    def test_stale_or_incomplete_environment(self):
        current = dict(system="Linux", arch="x86_64", dpi=120, source_date_epoch="1735689600",
                       engines={"candidate": "current"}, pdf_readers={"pypdf": "current"},
                       runner_sha256={"bench.py": "current"},
                       tools={"pdfinfo": "current", "bibtex": "current", "kpsewhich": "current"})
        report = dict(current, tools={"pdfinfo": "current"})
        review.check_environment(current, current, "extended")
        review.check_environment(report, current, "all")
        with self.assertRaisesRegex(ValueError, "Stale benchmark"):
            review.check_environment(report, current, "edits")
        for key in report:
            with self.subTest(field=key), self.assertRaises(ValueError):
                review.check_environment({**report, key: {}}, current, "all")

    def test_coverage_includes_seed_and_all_revisions(self):
        names = [name for name, _, _ in review.projects()]
        self.assertEqual(len(names), 18)
        self.assertEqual(names[-7:], ["seed", "unchanged", "first", "middle", "last", "preamble", "external"])
