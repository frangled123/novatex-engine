# SPDX-License-Identifier: GPL-2.0-or-later
"""Fail closed on wrong pins, artifacts, lookup results and engine routing."""

import gzip
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import bench_edits as edits, build_twins as native, check_twins as check


class NativeControls(unittest.TestCase):
    def test_independent_suites_cannot_hide_a_failed_worker(self):
        def fail_one(argv, **options):
            if "extended" in argv:
                raise subprocess.CalledProcessError(1, argv)
        out = self.root / "checks"
        out.mkdir()
        with patch.object(check.native, "destination", return_value=out), \
             patch.object(check, "verify_install", return_value=({"reference": "a", "candidate": "b"}, {})), \
             patch.object(check, "probe"), patch.object(check.subprocess, "run", side_effect=fail_one):
            with self.assertRaises(subprocess.CalledProcessError):
                check.check(self.root, out, suite_jobs=2)
            self.assertFalse((out / "verified.json").exists())
        with self.assertRaisesRegex(ValueError, "correctness workers"):
            check.check(self.root, out, suite_jobs=3)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.pin = json.loads(native.PIN.read_text())

    def test_verify_before_extracting(self):
        archive = self.root / "other.tar.gz"
        archive.write_bytes(gzip.compress(b"wrong tree"))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            native.verify(archive, self.pin)
        pin = dict(self.pin, archive_sha256=native.sha(archive))
        with patch.object(subprocess, "check_output", return_value=b"other\n"):
            with self.assertRaisesRegex(ValueError, "commit mismatch"):
                native.verify(archive, pin)
        with self.assertRaisesRegex(ValueError, "unmodified"):
            native.verify(archive, dict(pin, patches=["unknown.patch"]))

    def test_no_install_or_directory_reuse(self):
        with patch.object(native, "ROOT", self.root):
            with self.assertRaisesRegex(ValueError, "below out"):
                native.destination(self.root / "system")
            directory = native.destination(self.root / "out/twins")
            with self.assertRaises(FileExistsError):
                native.destination(directory)
        recipe = native.recipe(2)
        self.assertIn("CFLAGS=-O0", recipe[0])
        self.assertIn("CXXFLAGS=-O0", recipe[0])
        self.assertTrue(all("install" not in cmd for cmd in recipe))

    def test_refuse_replaced_candidate_or_format(self):
        (self.root / "bin").mkdir()
        fmt = self.root / "formats/lualatex.fmt"
        fmt.parent.mkdir()
        fmt.write_bytes(b"format")
        record = {"upstream": self.pin, "format_sha256": native.sha(fmt), "binaries": {}}
        for role, name in native.PROGRAMS.items():
            binary = self.root / "bin" / name
            built = self.root / role / "texk/web2c/luahbtex"
            built.parent.mkdir(parents=True)
            for path in (binary, built):
                path.write_text("identical, independently built")
            script = native.wrapper(self.root, role, {})
            record["binaries"][role] = {"sha256": native.sha(binary),
                                       "launcher_sha256": native.sha(script)}
        (self.root / "build.json").write_text(json.dumps(record))
        check.verify_install(self.root)
        (self.root / "bin/novatex").write_text("changed")
        with self.assertRaisesRegex(ValueError, "candidate binary"):
            check.verify_install(self.root)
        fmt.write_text("other")
        with self.assertRaisesRegex(ValueError, "format changed"):
            check.verify_install(self.root)

    def test_wrong_program_format_and_cache(self):
        job = self.root / "probe"
        job.mkdir()
        lookup = job / "main.lookup"
        cache = self.root / "cache"
        lookup.write_text("program=novatex\nengine=luahbtex\n")
        with self.assertRaisesRegex(ValueError, "Kpathsea"):
            check.observe(self.root, job)
        lookup.write_text(f"program=lualatex\nengine=luahbtex\ncache={cache}\n")
        recorder = job / "main.fls"
        recorder.write_text("INPUT lualatex.fmt\n")
        with self.assertRaisesRegex(ValueError, "loaded format"):
            check.observe(self.root, job)
        recorder.write_text("INPUT ../formats/lualatex.fmt\nINPUT ../foreign/lmroman10-regular.luc\n")
        with self.assertRaisesRegex(ValueError, "font cache"):
            check.observe(self.root, job)

    def test_matching_pdfs_cannot_hide_wrong_inputs(self):
        manifest = {"files": [{"kind": "format", "sha256": "fmt"}]}
        key = check.bench.measurements.digest(manifest)
        row = {"manifest_sha256": key}
        with self.assertRaisesRegex(ValueError, "read order"):
            check.check_pair(row, {"manifest_sha256": "other"}, {key: manifest}, "fmt")
        with self.assertRaisesRegex(ValueError, "Unexpected format"):
            check.check_pair(row, row, {key: manifest}, "other")
        with self.assertRaisesRegex(ValueError, "Invalid manifest"):
            check.check_pair(row, row, {key: {}}, "fmt")

    @unittest.skipUnless(sys.platform != "win32" and shutil.which("sh"),
                         "POSIX executable launcher requires a POSIX host and sh")
    def test_renamed_candidate_uses_explicit_format_and_preserves_arguments(self):
        (self.root / "bin").mkdir()
        executable = self.root / "bin/novatex"
        executable.write_text('#!/bin/sh\nprintf "%s\\n" "$TEXFORMATS" "$@"\n')
        executable.chmod(0o700)
        settings = {"TEXFORMATS": "an author's format"}
        script = native.wrapper(self.root, "candidate", settings)
        result = subprocess.check_output(["sh", script, "two words.tex"], text=True)
        self.assertEqual(result.splitlines(), ["an author's format", "--progname=lualatex",
                                               "--fmt=lualatex", "two words.tex"])

    def test_candidate_seed_and_retained_against_clean_reference(self):
        def fake(binary, folder, dpi, evidence):
            return {"aux": {}, "aux_before": {}, "passes": 2, "revision": "test"}

        with patch.object(edits, "build", side_effect=fake) as run, \
                patch.object(edits, "check_build", return_value=[]), \
                patch.object(edits, "check_pair", return_value=[]), \
                patch.object(edits.bench.measurements, "register_inputs", return_value="test"):
            edits.replay("ref", 120, 1, self.root, only="last", candidate="novatex")
        self.assertEqual([(c.args[0], c.args[1].name) for c in run.call_args_list],
                         [("novatex", "retained"), ("novatex", "retained"), ("ref", "last")])
