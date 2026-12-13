# SPDX-License-Identifier: GPL-2.0-or-later
"""Test fail-closed host checks without impersonating a successful native build."""

from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import bench, check_platform, measurements, session, setup_portable, windows_twins


class PlatformControls(unittest.TestCase):
    def test_all_install_trees_are_private_to_the_job(self):
        root = Path("out/dependencies/texlive").resolve()
        for arch in ("universal-darwin", "windows"):
            lines = setup_portable.install_profile(root, arch).splitlines()
            entries = dict(line.split(" ", 1) for line in lines)
            self.assertEqual(entries["binary_" + arch], "1")
            self.assertEqual(entries["instopt_adjustpath"], "0")
            for key in ("TEXDIR", "TEXMFLOCAL", "TEXMFSYSCONFIG", "TEXMFSYSVAR",
                        "TEXMFHOME", "TEXMFCONFIG", "TEXMFVAR"):
                self.assertTrue(Path(entries[key]).resolve().is_relative_to(root))
            self.assertNotEqual(entries["TEXMFSYSVAR"], entries["TEXMFVAR"])

    def test_non_linux_never_reads_proc_or_starts_worker(self):
        for system in ("darwin", "win32", "emscripten"):
            with self.subTest(system=system), patch.object(session.sys, "platform", system), \
                    patch.object(session.Path, "is_dir", side_effect=AssertionError), \
                    patch.object(session.subprocess, "Popen", side_effect=AssertionError):
                worker = session.Session("manager", "engine", Path("unused"))
                for operation in (worker.start, worker.submit):
                    with self.assertRaisesRegex(session.Declined, "linux-only"):
                        operation()

    def test_missing_proc_rejects_linux_worker(self):
        with patch.object(session.sys, "platform", "linux"), \
                patch.object(session.Path, "is_dir", return_value=False):
            with self.assertRaisesRegex(session.Declined, "missing-procfs"):
                session.require_worker("manager")

    def test_identify_pe_machine_without_inferring_from_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "engine.exe"
            for machine, arch in ((0x8664, "x64"), (0xAA64, "arm64"), (0xFFFF, "unknown")):
                image.write_bytes(b"MZ" + bytes(58) + struct.pack("<I", 64)
                                  + b"PE\0\0" + struct.pack("<H", machine))
                self.assertEqual(check_platform.pe_arch(image), arch)
            image.write_bytes(b"ELF")
            with self.assertRaises(ValueError):
                check_platform.pe_arch(image)

    def test_windows_recipe_builds_the_pin_twice_without_installing(self):
        script = windows_twins.script(2)
        for item in ("for role in reference candidate", "--host=x86_64-w64-mingw32",
                     "CFLAGS=-O0", "CXXFLAGS=-O0", "texk/web2c/luahbtex.exe"):
            self.assertIn(item, script)
        self.assertNotIn("make install", script)

    def test_engine_flags_are_distinct_arguments(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(bench, "run", side_effect=RuntimeError("stop")) as invoke:
            program = ("a b.exe", "--progname=lualatex", "--fmt=lualatex")
            with self.assertRaisesRegex(RuntimeError, "stop"):
                bench.compile_project(program, Path(tmp), {})
            args = invoke.call_args.args[0]
            self.assertEqual(tuple(args[:3]), program)
            self.assertIn("-no-shell-escape", args)
            self.assertEqual(args[-1], "main.tex")

    def test_windows_memory_failure_never_yields_a_zero_measurement(self):
        with patch.object(measurements, "WINDOWS_RSS", True), \
                patch.object(subprocess, "Popen") as launch, \
                patch.object(measurements, "windows_peak_kib", side_effect=OSError):
            launch.return_value.__enter__.return_value.communicate.return_value = (b"", b"")
            samples = []
            with self.assertRaises(OSError):
                measurements.timed_process(["engine"], ".", {}, samples)
            self.assertIsNone(samples[0]["peak_rss_kib"])
