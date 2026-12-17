# SPDX-License-Identifier: GPL-2.0-or-later
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from tools import checkpoint, checkpoint_corpus, verify_checkpoint as verify


class CheckpointTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("rustc"), "Rust toolchain not installed")
    def test_checkpoint_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp)/("ledger.exe" if sys.platform == "win32" else "ledger")
            source = verify.build.ROOT/"engine/checkpoint.rs"
            subprocess.run(["rustc", "--edition=2021", "--test", source, "-o", binary],
                           check=True, timeout=90)
            subprocess.run([binary], check=True, timeout=20)

    def test_real_physical_tail(self):
        _, _, name, edits = checkpoint_corpus.notebook()
        a, b = [edit[1][name] for edit in edits[:2]]
        self.assertEqual(a.count(br"\chapter{"), 24)
        first = next(i for i, pair in enumerate(zip(a, b)) if pair[0] != pair[1])
        self.assertGreater(first, .9*len(a))
        self.assertEqual(len(checkpoint_corpus.FROZEN), 3)

    def test_false_resume_or_output_only_is_rejected(self):
        valid = dict(execution=[100, 20, 3, 80, 2, 1], resume=1, boundary=dict(lines=20, pages=3))
        verify.check_execution(valid)
        for field in (0, 1, 2, 3, 4):
            bad = valid["execution"].copy()
            bad[field] = 0
            with self.assertRaises(ValueError):
                verify.check_execution(dict(valid, execution=bad))
        with self.assertRaises(ValueError):
            verify.check_execution(dict(valid, reason="fallback"))

    def test_unsafe_and_uncontrolled_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = dict(FORCE_SOURCE_DATE="1", SOURCE_DATE_EPOCH="0")
            entry = "project.tex"

            def why(data):
                (root/entry).write_bytes(data)
                return checkpoint.eligibility(root, env, entry, {entry: data})

            self.assertEqual(why(b"short"), "no-aux")
            (root/"project.aux").write_bytes(b"")
            self.assertIsNone(why(br"\newcount\reading"))
            for src in (br"\directlua{}", br"\openout1", br"\time", br"\csname", br"\uniformdeviate"):
                self.assertEqual(why(src), "dynamic")
            (root/"trace.data").write_bytes(b"")
            self.assertEqual(why(b"x"), "unknown-output")
            env.clear()
            self.assertEqual(why(b"x"), "clock")
