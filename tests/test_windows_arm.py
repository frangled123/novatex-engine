# SPDX-License-Identifier: GPL-2.0-or-later

from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from tools import windows_msys as msys, windows_process as process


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
