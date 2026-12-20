# SPDX-License-Identifier: GPL-2.0-or-later
"""Check mixed ownership and bounds using the same header as the engine."""
from pathlib import Path
from copy import deepcopy
import platform
import shutil
import struct
import subprocess
import tempfile
import unittest

from tools import build_kernel as build, kernel_results

PROBE = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define NV_POOL_SLOTS 3u
#define NV_POOL_LIVE 2u
#define NV_POOL_BYTES 7u
#define xmalloc(n) malloc(n)
#define xfree(s) do { free(s); (s) = NULL; } while (0)
static int nv_bulk25 = 1;
static void nv_bulk_corrupt25(void) { exit(73); }
#include "string_slab.h"
int main(int argc, char **argv)
{
    int mode = atoi(argv[1]);
    if (mode == 1) nv_slab_begin(4);
    if (!nv_slab_begin(3)) return 1;
    unsigned char *a = nv_slab_string(3);
    if (mode == 2) nv_slab_string(1);
    if (mode == 3) nv_slab_check();
    unsigned char *b = nv_slab_string(0);
    if (mode == 4) nv_slab_string(0);
    if (mode == 5) nv_slab_string(UINT32_MAX);
    nv_slab_check();
    if (b-a != 5 || nv_slab_begin(3)) return 2;
    b[0] = 0;
    nv_release_string(&a);
    if (a || !nv_strings.base) return 3;
    a = xmalloc(9);
    unsigned char *later = a;
    nv_release_string(&b);
    if (b || nv_strings.base || later != a) return 4;
    nv_release_string(&a);
    nv_release_string(&a);
    return a != NULL;
}
"""


class Pool(unittest.TestCase):
    def test_every_launch_and_control(self):
        study = kernel_results.study
        data = study.f.DATA/"round26"
        read = study.f.study.source.read
        audit = read(data/"audit.json", "f4c6a5bc4cefb89776c4f2be44b87738cab805be952d2d8086ea1f9e2184f99c")
        self.assertTrue(audit["complete"])
        self.assertEqual(len(audit["rows"]), 14)
        self.assertEqual(sum(len(r[-1]) for r in audit["rows"]), 28)
        cases = study.f.read(study.f.DATA/"round25/audit25.json", "audit", False)["cases"]
        for series, pin in kernel_results.PINS.items():
            entry = read(data/(series+".json"), pin)
            info, keys = study.header(series), study.SETS[series]
            study.check(entry, series, cases, info, keys)
            for field in ("switches", "builds", "groups"):
                bad = deepcopy(entry)
                if field == "switches":
                    bad[field]["pool"] = bad[field]["withdraw"]
                elif field == "builds":
                    bad[field]["kernel"] = bad[field]["bulk"]
                else:
                    bad[field][0]["rounds"][0][0][0] = 0
                with self.assertRaises(ValueError):
                    study.check(bad, series, cases, info, keys)

    def test_pool_size_includes_holes_empty_strings_and_spare_bytes(self):
        def words(*values):
            return struct.pack("<"+"i"*len(values), *values)
        header = words(0x57325458, 1, 4)+b"tex\0"+words(0x57325458, 0, 0, 0, 0, 4)
        payload = words(-1, 0, 3)+b"a\0b"
        self.assertEqual(build.pool_shape(header+payload), dict(slots=3, live=2, bytes=7))
        for data in (header[:-1], header+payload[:-1], header+words(-2, 0, 0),
                     header+words(0, 0, 2**31-1), header[:-4]+words(-1)):
            with self.assertRaises(ValueError):
                build.pool_shape(data)

    @unittest.skipUnless(platform.system() == "Linux" and shutil.which("gcc"), "Linux C control")
    def test_real_allocator_reuse_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/"probe"
            subprocess.run(["gcc", "-std=c11", "-O2", "-I", build.ROOT/"engine", "-x", "c",
                            "-", "-o", exe], input=PROBE.encode(), check=True)
            for mode in range(6):
                p = subprocess.run([exe, str(mode)], env={"NOVATEX_POOL": "1"}, capture_output=True)
                self.assertEqual(p.returncode, 73 if mode else 0, p.stderr)
                if not mode:
                    self.assertIn(b"fallback busy", p.stderr)
