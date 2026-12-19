# SPDX-License-Identifier: GPL-2.0-or-later
"""Test fail-closed host checks without impersonating a successful native build."""

import hashlib
import io
import json
import lzma
from pathlib import Path
import struct
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from tools import bench, build_twins, check_platform, measurements, session, setup_portable, windows_twins


class PlatformControls(unittest.TestCase):
    def test_font_transport_uses_working_installer_mirror_first(self):
        first, second = setup_portable.MIRRORS
        with patch.object(setup_portable, "fetch") as fetch, patch.object(setup_portable, "install_fandol") as install:
            fetch.side_effect = [subprocess.CalledProcessError(28, "curl"), None]
            setup_portable.provision_fandol(Path("tree"), second)
            self.assertEqual([call.args[0] for call in fetch.call_args_list],
                             [base.removesuffix("/systems/texlive/tlnet") + "/obsolete/fonts/fandol.zip"
                              for base in (second, first)])
            install.assert_called_once()
            fetch.reset_mock()
            fetch.side_effect = None
            install.side_effect = ValueError("digest mismatch")
            with self.assertRaisesRegex(ValueError, "digest"):
                setup_portable.provision_fandol(Path("tree"), first)
            fetch.assert_called_once()
            fetch.side_effect = subprocess.CalledProcessError(28, "curl")
            with self.assertRaisesRegex(RuntimeError, "reachable"):
                setup_portable.provision_fandol(Path("tree"), first)

    def test_private_font_tree_uses_only_registered_files(self):
        self.assertNotIn("fandol", setup_portable.PACKAGES)
        self.assertEqual(sum(n.endswith(".otf") for n in setup_portable.FANDOL), 6)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "test.zip"
            valid = b"font fixture"
            keys = {"Song.otf": hashlib.sha256(valid).hexdigest(), "COPYING": hashlib.sha256(b"GPL").hexdigest()}
            with patch.object(setup_portable, "FANDOL", keys):
                for data in (None, b"changed", b"GPL"):
                    with zipfile.ZipFile(archive, "w") as z:
                        z.writestr("fandol/Song.otf", valid)
                        z.writestr("fandol/../../unexpected", b"extra")
                        if data:
                            z.writestr("fandol/COPYING", data)
                    if data != b"GPL":
                        with self.assertRaises(ValueError):
                            setup_portable.install_fandol(root / "tex", archive)
                        self.assertFalse((root / "tex").exists())
                    else:
                        setup_portable.install_fandol(root / "tex", archive)
            local = root / "tex/texmf-local"
            self.assertEqual((local / "fonts/opentype/public/fandol/Song.otf").read_bytes(), valid)
            self.assertEqual((local / "doc/fonts/fandol/COPYING").read_bytes(), b"GPL")
            self.assertFalse((root / "unexpected").exists())

    def test_snapshot_catalog_distinguishes_missing_metadata_from_a_real_entry(self):
        data = (b"name 00texlive.config\n\nname tenkana.x86_64-linux\nrevision 20\n"
                b" bin/x86_64-linux/tenkana\n\nname unrelated\nrevision 99\n")
        with patch("builtins.print"), patch.object(subprocess, "check_output",
                side_effect=[b"{}", lzma.compress(data)]):
            record = check_platform.snapshot_catalog()
        self.assertEqual(record["ctan"], {"unavailable": "ValueError"})
        self.assertEqual(record["texlive"], ["name tenkana.x86_64-linux", "revision 20",
                                            " bin/x86_64-linux/tenkana"])

    def test_platform_poppler_bootstrap_verifies_archive_before_using_the_binary(self):
        for target, path in (("osx-64", "bin/micromamba"), ("win-64", "Library/bin/micromamba.exe")):
            contents = io.BytesIO()
            with tarfile.open(fileobj=contents, mode="w:bz2") as bundle:
                item = tarfile.TarInfo(path)
                item.size = 5
                bundle.addfile(item, io.BytesIO(b"probe"))
            data = contents.getvalue()
            package = {"basename": target + "/archive.tar.bz2", "attrs": {"build_number": 1},
                       "sha256": hashlib.sha256(data).hexdigest()}

            def fetch(url, dest):
                if dest.suffix == ".json":
                    dest.write_text(json.dumps({"distributions": [package]}))
                else:
                    self.assertTrue(url.endswith(package["basename"]))
                    dest.write_bytes(data)

            with tempfile.TemporaryDirectory() as tmp, patch("builtins.print"), \
                    patch.object(setup_portable, "DEST", Path(tmp)), \
                    patch.object(setup_portable, "fetch", fetch), patch.object(subprocess, "run") as run:
                folder = setup_portable.conda_poppler(target)
                self.assertEqual(folder, Path(tmp) / "poppler" / Path(path).parent)
                args = run.call_args.args[0]
                self.assertEqual(args[args.index("--platform") + 1], target)
                self.assertIn("--override-channels", args)
                self.assertEqual(args[0].read_bytes(), b"probe")
                package["sha256"] = "bad"
                with self.assertRaisesRegex(RuntimeError, "checksum mismatch"):
                    setup_portable.conda_poppler(target)
                run.assert_called_once()

    def test_mach_o_diagnostics_keep_real_changes_and_original_image(self):
        def image(uuid, payload, signature):
            header = struct.pack("<8I", 0xFEEDFACF, 0, 0, 0, 2, 40, 0, 0)
            return (header + struct.pack("<II", 0x1B, 24) + uuid * 16
                    + struct.pack("<IIII", 0x1D, 16, 76, 4) + payload + signature)
        source = image(b"a", b"code", b"sign")
        same = image(b"b", b"code", b"cert")
        changed = image(b"a", b"data", b"sign")
        self.assertEqual(build_twins.macho_diagnostics(source), build_twins.macho_diagnostics(same))
        self.assertNotEqual(build_twins.macho_diagnostics(source), build_twins.macho_diagnostics(changed))
        self.assertNotEqual(source, same)
        with self.assertRaises(ValueError):
            build_twins.macho_diagnostics(source[:-1])

    def test_mach_o_sections_and_independent_object_files(self):
        header = struct.pack("<8I", 0xFEEDFACF, 0, 0, 0, 1, 152, 0, 0)
        segment = struct.pack("<II16s4Q4I", 0x19, 152, b"__TEXT", 0, 4, 184, 4, 0, 0, 1, 0)
        section = struct.pack("<16s16s2Q8I", b"__text", b"__TEXT", 0, 4, 184, *([0] * 7))
        result = build_twins.macho_diagnostics(header + segment + section + b"code")
        self.assertEqual(result["sections"], {"__TEXT,__text": hashlib.sha256(b"code").hexdigest()})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for role in build_twins.PROGRAMS:
                (root / role).mkdir()
                (root / role / "shared.o").write_bytes(b"same")
                (root / role / "code.o").write_text(role)
            (root / "candidate" / "extra.o").write_bytes(b"other")
            self.assertEqual(build_twins.compare_objects(root),
                             {"reference": 2, "candidate": 3, "different": 2,
                              "first_differences": ["code.o", "extra.o"]})

    def test_apple_reproducible_link_probe_refuses_ignored_or_unknown_flag(self):
        with tempfile.TemporaryDirectory() as tmp, patch("builtins.print"), \
                patch.object(subprocess, "run") as run:
            root = Path(tmp)
            run.return_value = subprocess.CompletedProcess([], 0, "", "")
            self.assertEqual(build_twins.apple_link_flags(root, {}), {})
            (root / "link-probe").touch()
            self.assertEqual(build_twins.apple_link_flags(root, {}), {"LDFLAGS": "-Wl,-reproducible"})
            for code in (0, 1):
                run.return_value = subprocess.CompletedProcess([], code, "", "ignored flag")
                self.assertEqual(build_twins.apple_link_flags(root, {}), {})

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

    def test_windows_arm_unknown_wow_field_does_not_relabel_x64_python(self):
        with patch.object(check_platform, "pe_arch", side_effect=["x64", "x64", "arm64"]):
            actual = check_platform.windows_architectures(0xAA64, 0, "python", "tex", "poppler")
        self.assertEqual(actual["host"], "arm64")
        self.assertEqual(actual["python"], "x64")
        self.assertEqual(actual["python_mode"], "emulated")
        self.assertEqual(actual["mode"], "emulated")
        self.assertEqual(actual["poppler_mode"], "native")

    def test_windows_recipe_builds_the_pin_twice_without_installing(self):
        script = windows_twins.script(2)
        for item in ("for role in reference candidate", "--host=x86_64-w64-mingw32",
                     "CFLAGS=-O0", "CXXFLAGS=-O0", "texk/web2c/luahbtex.exe",
                     "make -j2 -C texk/web2c luahbtex.exe >>build.log"):
            self.assertIn(item, script)
        self.assertNotIn("make install", script)
        extractions = [line for line in script.splitlines() if line.startswith("tar -xzf")]
        self.assertEqual(len(extractions), 2)
        self.assertTrue(extractions[0].endswith("*/" + windows_twins.TARGET + "'"))
        self.assertEqual(extractions[0].split(" --wildcards")[0], extractions[1])
        self.assertNotIn("--exclude", script)
        self.assertNotIn("-Wno", script)
        self.assertIn("zziplib-src/zzip/plugin.o: private CFLAGS += -include ../../../zzip-ucrt.h", script)
        self.assertLess(script.index("./zzip-control.exe"), script.index("texk/web2c luahbtex.exe"))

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
