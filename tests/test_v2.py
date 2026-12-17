# SPDX-License-Identifier: GPL-2.0-or-later
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

from tools import v2_corpus, verify_v2 as verify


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
        good = b"NV2 A 8 1 1 1 1 1 1 2\nNV2 reset 0"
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
