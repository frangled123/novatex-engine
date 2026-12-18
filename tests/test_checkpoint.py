# SPDX-License-Identifier: GPL-2.0-or-later
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tools import checkpoint, checkpoint_corpus, checkpoint_guard, verify_checkpoint as verify
from tools import verify_token_bodies, build_continuation


class CheckpointTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("rustc"), "Rust toolchain not installed")
    def test_checkpoint_ledger(self):
        tmp = tempfile.TemporaryDirectory()
        try:
            for key in ("checkpoint", "checkpoint_tokens", "continuation_tokens", "frame_tokens", "arena"):
                binary = Path(tmp.name)/(key+(".exe" if sys.platform == "win32" else ""))
                source = verify.build.ROOT/"engine"/(key+".rs")
                if key == "continuation_tokens":
                    source = Path(tmp.name)/"runs.rs"
                    source.write_bytes(build_continuation.rust_source())
                subprocess.run(["rustc", "--edition=2021", "--test", source, "-o", binary],
                               check=True, timeout=90)
                subprocess.run([binary], check=True, timeout=20)
        finally:
            for i in range(8):
                try:
                    tmp.cleanup()
                    break
                except OSError as exc:
                    if getattr(exc, "winerror", None) not in (5, 32, 145) or i == 7:
                        raise
                    time.sleep(.02 * 2**i)

    def test_count_chain_loads_even_when_compilation_fails(self):
        raw = b"NVSPAN 70 20 13 29 100 6 3"
        self.assertEqual(verify_token_bodies.decode(raw)["old_reads"], 59)
        for bad in (b"", raw.replace(b" 70 ", b" 110 "), raw.replace(b" 29 ", b" 0 "),
                    raw+b"\n"+raw, raw+b"\nNovaTeX span fallback mode-or-allocation"):
            with self.assertRaises(ValueError):
                verify_token_bodies.decode(bad)

    def test_writer_rewrite_leaves_read_expressions_alone(self):
        src = '#include "ptexlib.h"\ntoken_info(a) = token_link(b);\nif (token_link(b)==0) return;'
        generated = verify.build.token_hooks("tex/align.c", src, True)
        self.assertIn("cp_value(a) = token_link(b);", generated)
        self.assertIn("if (token_link(b)==0) return;", generated)
        with self.assertRaises(ValueError):
            verify.build.token_hooks("tex/align.c", src+src, True)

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
        for field in (0, 1, 2, 3):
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

    def test_digest_without_file_digest(self):
        legacy = SimpleNamespace(sha256=hashlib.sha256)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"data"
            for data in (b"", bytes(range(256))*2048+b"tail"):
                path.write_bytes(data)
                expected = checkpoint_guard.identity(path)
                self.assertEqual(expected[-1], hashlib.sha256(data).digest())
                with patch.object(checkpoint_guard, "hashlib", legacy):
                    self.assertEqual(checkpoint_guard.identity(path), expected)

    @patch.object(checkpoint_guard, "hashlib", SimpleNamespace(sha256=hashlib.sha256))
    def test_search_without_file_digest(self):
        self.check_search()

    def test_recorded_fonts_and_search_misses(self):
        self.check_search()

    def check_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            live = root/"job"
            live.mkdir()
            front, back = root/"A", root/"B"
            front.mkdir()
            back.mkdir()
            dep = back/"here.sty"
            dep.write_bytes(b"alpha")
            font = root/"face.otf"
            font.write_bytes(b"equal")
            record = live/"job.fls"
            record.write_text(f"INPUT job.tex\nINPUT {dep}\n")
            (live/"job.log").write_text(f"<{font}>")
            self.assertTrue(checkpoint_guard.local_inputs(live, "job", "job.tex"))
            record.write_text("INPUT job.tex\nINPUT ./job.tex\n")
            self.assertFalse(checkpoint_guard.local_inputs(live, "job", "job.tex"))
            env = {"TEXINPUTS": os.pathsep.join(map(str, [front, back]))}
            obs = checkpoint_guard.Observation(live, env, "job", [dep])
            self.assertIsNone(obs.valid(env))
            self.assertEqual(obs.valid({"TEXINPUTS": os.pathsep.join(map(str, [back, front]))}),
                             "search-changed")
            (front/dep.name).write_bytes(dep.read_bytes())
            self.assertEqual(obs.valid(env), "search-changed")
            (front/dep.name).unlink()
            st = font.stat()
            font.write_bytes(b"other")
            os.utime(font, ns=(st.st_atime_ns, st.st_mtime_ns))
            self.assertEqual(obs.valid(env), "dependency-changed")
            font.unlink()
            self.assertEqual(obs.valid(env), "observation-lost")

    def test_dynamic_dependencies_cannot_enter_the_live_stack(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"project.aux").write_bytes(b"")
            env = dict(FORCE_SOURCE_DATE="1", SOURCE_DATE_EPOCH="0")
            for extra in ("code.lua", "module.so", "module.dll", "script.sty"):
                files = {"project.tex": b"x", extra: b"new"}
                self.assertEqual(checkpoint.eligibility(root, env, "project.tex", files), "open-input-set")
            for source in (br"\luafunction", br"\catcode", br"\pdfextension", b"a\rb", b"a\0"):
                self.assertIsNotNone(checkpoint.eligibility(root, env, "project.tex",
                                                           {"project.tex": source}))
