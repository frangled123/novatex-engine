# SPDX-License-Identifier: GPL-2.0-or-later
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools import verify_stream as stream

CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")


class Stream(unittest.TestCase):
    @unittest.skipUnless(CC, "C compiler unavailable")
    def test_native_continuations(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp)/"stream.exe"
            src = Path(__file__).with_name("stream_control.c")
            for extra in ([], ["-DNVCP_AUDIT"]):
                subprocess.run([CC, "-std=c11", "-O2", *extra, "-I", stream.build.ROOT/"engine",
                                src, "-o", binary], check=True, timeout=60)
                subprocess.run([binary], cwd=tmp, check=True, timeout=30)
