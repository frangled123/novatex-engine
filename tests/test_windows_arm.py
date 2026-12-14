# SPDX-License-Identifier: GPL-2.0-or-later

from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import measurements, windows_measure, windows_msys as msys, windows_process as process
from tools import windows_twins as twins


class WindowsArm(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def image(self, name, machine=0xAA64):
        path = self.root / name
        path.write_bytes(b"MZ" + bytes(58) + struct.pack("<I", 64) +
                         b"PE\0\0" + struct.pack("<H", machine))
        return path

    def test_real_image_and_process_must_match(self):
        image = self.image("luahbtex.exe")
        dll = self.image("lua.dll")
        def probe(path=image, machine="arm64", wow=0):
            return process.check_identity("arm64", "arm64", machine, wow, image, path,
                                          [dll], self.root)
        self.assertEqual(probe()["mode"], "native")
        for other in (self.image("launcher.exe"), self.image("intel.exe", 0x8664)):
            with self.assertRaises(RuntimeError):
                probe(other)
        with self.assertRaises(RuntimeError):
            probe(machine="x64")
        with self.assertRaises(RuntimeError):
            probe(wow=0x8664)

    def test_foreign_dll_and_emulated_process(self):
        image = self.image("luahbtex.exe")
        intel = self.image("old.dll", 0x8664)
        with self.assertRaisesRegex(RuntimeError, "DLL"):
            process.check_identity("arm64", "arm64", "arm64", 0, image, image, [intel], self.root)
        with self.assertRaisesRegex(RuntimeError, "DLL"):
            process.check_identity("arm64", "arm64", "arm64", 0, image, image,
                                   [self.image("native.dll")], self.root / "bin")
        x64 = self.image("emulated.exe", 0x8664)
        info = process.check_identity("x64", "arm64", "x64", 0, x64, x64, [intel], self.root)
        self.assertEqual(info["mode"], "emulated")

    def test_only_dated_vendor_base(self):
        with self.assertRaises(RuntimeError):
            msys.base_name('href="../msys2-base-x86_64-20261012.sfx.exe"')
        name = "msys2-base-x86_64-20261012.sfx.exe"
        self.assertEqual(msys.base_name('href="' + name + '"'), name)

    def test_lua_acknowledgement_handles_binary_crlf(self):
        path = self.root / "probe.lua"
        path.write_text(process.PROBE, newline="\n")
        for token in (b"done", b"done\r\n", b"fail"):
            result = subprocess.run(["luahbtex", "--luaonly", path.name], cwd=self.root,
                                    input=token, capture_output=True, timeout=30)
            self.assertIn(b"NovaTeX ready", result.stdout)
            self.assertEqual(result.returncode == 0, token.startswith(b"done"))

    def test_compilers_and_matches(self):
        # System32/bash.exe may be the WSL installer. Use the same interpreter
        # as the Windows recipes or a Git for Windows shell, never that stub.
        if sys.platform == "win32":
            bash = next((p for p in (twins.MSYS / "usr/bin/bash.exe",
                                      Path("C:/Program Files/Git/bin/bash.exe")) if p.is_file()), None)
        else:
            bash = shutil.which("bash")
        self.assertEqual(twins.commands(1, twins.ARM)[0][-2:],
                         twins.commands(1, twins.CONTROL_X64)[0][-2:])
        for target, host in [(twins.ARM, "aarch64"), (twins.CONTROL_X64, "x86_64"),
                             (twins.UCRT, "x86_64")]:
            script = twins.script(1, target, role="reference")
            self.assertIn("--host=" + host + "-w64-mingw32", script)
            self.assertIn("export PATH=/" + target.prefix + "/bin:/usr/bin:/bin", script)
            self.assertIn("export CC=" + target.cc, script)
            self.assertNotIn("tar -x", script)
            self.assertIn("for role in reference;", script)
            if bash:
                subprocess.run([bash, "-n"], input=script.encode(), check=True, timeout=10)
        with self.assertRaises(ValueError):
            twins.script(1, twins.ARM, role="../bad")
        if not bash:
            self.skipTest("No MSYS2, Git for Windows or POSIX Bash for shell syntax checks")

    def test_same_host_control_rejects_substitutes(self):
        def record(arch, mode):
            return dict(upstream="pin", texmf_cnf_sha256="tree", flags="-O0", clang_version="v1",
                        processes=dict(reference=dict(host="arm64", pe=arch, machine=arch, mode=mode)))
        a, b = record("arm64", "native"), record("x64", "emulated")
        windows_measure.comparable(dict(arm64=a, x64=b))
        for other in (a, {**b, "flags": "-O2"}, {**b, "upstream": "other"},
                      {**b, "clang_version": "v2"}, record("x64", "native")):
            with self.assertRaises(RuntimeError):
                windows_measure.comparable(dict(arm64=a, x64=other))

    def test_timed_observer_cannot_outlive_a_failed_check(self):
        image = self.root / "reference.exe"
        with self.assertRaises(RuntimeError), process.verify_passes({image: "arm64"}):
            measurements.WINDOWS_OBSERVER.get()(object(), self.root / "other.exe", {})
        self.assertIsNone(measurements.WINDOWS_OBSERVER.get())
        with self.assertRaises(RuntimeError), process.verify_passes({image: "arm64"}):
            pass
        sample = {}
        with patch("builtins.print"), patch.object(process, "inspect", return_value=123):
            # A synthetic handle is not evidence about the machine running this test.
            with process.verify_passes({image: "arm64"}):
                measurements.WINDOWS_OBSERVER.get()(object(), image, sample)
        self.assertEqual(sample["process"], 123)
        self.assertIsNone(measurements.WINDOWS_OBSERVER.get())

    def test_dispersion_keeps_the_long_run(self):
        data = windows_measure.distribution([dict(ms=v, first_pass_ms=v, peak_rss_kib=v)
                                            for v in (100, 3, 2, 1)])
        self.assertEqual(data["ms"], {"min": 1, "max": 100, "median": 2.5, "mad": 1})

    def test_only_the_local_dump_can_differ(self):
        fmt = self.root / "lualatex.fmt"
        cache = self.root / "cache"
        cache.mkdir()
        folder = self.root / "project"
        folder.mkdir()
        (folder / "main.log").write_text("")
        source = folder / "main.tex"
        source.write_bytes(b"original")
        font = "lmroman10-regular.luc"
        fls = folder / "main.fls"
        fls.write_text(f"INPUT {fmt}\nINPUT main.tex\nINPUT {cache / font}\n")
        def catalog(content):
            fmt.write_bytes(content)
            return windows_measure.normalized_inputs(folder, fmt, cache, measurements.sha(content))
        first = catalog(b"arm64")
        self.assertEqual(first, catalog(b"x64"))
        source.write_bytes(b"unrelated edit")
        self.assertNotEqual(first, catalog(b"x64"))
        with self.assertRaisesRegex(RuntimeError, "Stale format"):
            windows_measure.normalized_inputs(folder, fmt, cache, measurements.sha(b"arm64"))
        fls.write_text(f"INPUT {fmt}\nINPUT main.tex\nINPUT {self.root / font}\n")
        with self.assertRaisesRegex(RuntimeError, "private"):
            catalog(b"arm64")
        fls.write_text(f"INPUT {self.root / 'foreign.fmt'}\nINPUT {cache / font}\n")
        with self.assertRaisesRegex(RuntimeError, "format path"):
            catalog(b"arm64")
