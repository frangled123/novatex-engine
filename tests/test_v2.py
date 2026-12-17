# SPDX-License-Identifier: GPL-2.0-or-later
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from tools import v2_corpus, v2_state, verify_v2 as verify


class V2Controls(unittest.TestCase):
    @unittest.skipUnless(shutil.which("rustc"), "Rust toolchain not installed")
    def test_v2_allocator_leases_and_limits(self):
        tmp = tempfile.TemporaryDirectory()
        try:
            exe = Path(tmp.name)/("arena.exe" if os.name == "nt" else "arena")
            subprocess.run(["rustc", "--edition=2021", "--test", verify.ROOT/"engine/v2/arena.rs",
                            "-o", exe], check=True, timeout=80)
            subprocess.run([exe], check=True, timeout=20)
        finally:
            for i in range(8):
                try:
                    tmp.cleanup()
                    break
                except OSError as exc:
                    if getattr(exc, "winerror", None) not in (5, 32, 145) or i == 7:
                        raise
                    time.sleep(.02 * 2**i)

    def test_v2_traces_reject_missing_regions_and_silent_fallback(self):
        good = b"NV2 A 8 1 1 1 1 1 1 2 0\nNV2 reset 0"
        verify.check_trace(verify.decode(good, None), "A")
        for raw in (good.replace(b"reset 0", b"reset 1"), good.replace(b"A 8", b"A 9"),
                    good.replace(b"1 2", b"0 3"), good+b"\nNovaTeX V2 fallback A"):
            with self.assertRaises(ValueError):
                verify.check_trace(verify.decode(raw, None), "A")

    def test_v2_frozen_groups_and_local_edits(self):
        ids = v2_corpus.STUDY + v2_corpus.HELD + tuple(r[0] for r in v2_corpus.EXTRA)
        self.assertEqual(len(set(ids)), 15)
        for key, _, base, entry, files, (name, old, new) in v2_corpus.EXTRA:
            if base != "repo":
                continue
            for path, digest in files.items():
                data = (verify.FIXTURES/path).read_bytes()
                self.assertEqual(v2_corpus.prior.checksum(data), digest)
                if Path(path).name == name:
                    self.assertEqual(data.count(old.encode()), 1)
                    self.assertNotEqual(old, new)

    def test_v2_immutable_image_and_stale_channels(self):
        if sys.platform != "linux" or not hasattr(os, "memfd_create"):
            with self.assertRaisesRegex(ValueError, "requires Linux"):
                v2_state.Session("B")
            return
        with v2_state.Session("B") as session:
            cfg, (fd,) = session.begin({"NOVATEX_V2_A": "1", "NOVATEX_V2_BASE": "0"})
            self.assertNotIn("NOVATEX_V2_A", cfg)
            self.assertEqual(cfg["NOVATEX_V2_BASE"], str(fd))
            with self.assertRaisesRegex(ValueError, "busy"):
                session.begin({})
            os.write(fd, b"isolated")
            v2_state.seal(fd)
            with self.assertRaises(OSError):
                os.pwrite(fd, b"x", 0)
            session.finish()
            self.assertEqual(session.begin({})[1], (fd,))
            self.assertEqual(os.pread(fd, 8, 0), b"isolated")
            session.finish()
        with self.assertRaisesRegex(ValueError, "Expired"):
            session.begin({})
        with v2_state.Session("B") as session:
            session.begin({})
            with self.assertRaisesRegex(ValueError, "seal"):
                session.finish()

    def test_v2_scanner_coverage_is_accounted(self):
        c = [1, 2, 3, 4, 6, 2, 1, 2, 3, 4, 1, 0, 1, 3, 1, 1]
        verify.check_trace({"C": c}, "C")
        for i in (0, 1, 2, 3, 7, 8, 9, 10, 12, 14, 15):
            with self.assertRaises(ValueError):
                verify.check_trace({"C": c[:i]+[0]+c[i+1:]}, "C")

    def test_v2_requires_real_format_hits(self):
        verify.check_trace({"B": [1, 100, 900, 400]}, "B")
        for trace in ([0, 0, 100, 50], [2, 100, 900, 400], [1, 100, 100, 200]):
            with self.assertRaises(ValueError):
                verify.check_trace({"B": trace}, "B")
