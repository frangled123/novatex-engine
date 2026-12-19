# SPDX-License-Identifier: GPL-2.0-or-later
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import unittest

from tools import verify_bulk25 as verify

PROBE = r"""
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <errno.h>
#include <sys/stat.h>
#include <stdint.h>
#define NV_LAYOUT_OWNER
#define NV_DATA_CRC 0
#define NV_RUN_CRC 0
#define LOWPART 128
#define MIDPART 128
#define HIGHPART 128
#define crc32(a,b,c) 0
typedef uint64_t smemory_word, sa_tree_item;
typedef int boolean;
static int ini_version, ready_already = 314159;
static void nv_bad_format(const char *why) { puts(why); exit(73); }
#include "layout.h"
#include "bulk25.h"
const uint32_t nv_runs24[2][NV_RUNS] = {{0x04000001, 0x08000001}, {4, 1}};
const unsigned char nv_native24[NV_NATIVE] = {1,0,0,0,2,0,0,0,3,0,0,0,4};
int main(int argc, char **argv)
{
    int mode = atoi(argv[1]);
    nv_layout_active = nv_bulk25 = 1;
    nv_left = 4;
    if (mode == 1) nv_run = 1;
    if (mode == 2) nv_offset = NV_NATIVE - 4;
    nv_window25 w = nv_window_open25();
    if (mode == 3) nv_part25(&w, 0);
    if (mode == 4) nv_part25(&w, UINT32_MAX);
    if (*nv_part25(&w, 2) != 1 || nv_offset != 0) return 2;
    if (mode == 5) nv_part25(&w, 3);
    if (mode == 6) nv_layout_take(4, 1, 1);
    if (mode == 7) w.base++;
    nv_window_end25(w);
    if (mode == 8) nv_window_end25(w);
    w = nv_window_open25();
    if (*nv_part25(&w, 2) != 3) return 3;
    nv_window_end25(w);
    return nv_run != 1 || nv_left != 1 || nv_offset != 16;
}
"""


class Bulk(unittest.TestCase):
    def test_frozen_three_way_and_replacements(self):
        source = verify.study25.source
        log = source.read(source.DATA/"bulk25.json",
                          "d2ac8d4b4dccb7b482f23803e4371f77121d121fc9ab47fc8f48f11b5c5a240f")
        self.assertTrue(log["complete"])
        self.assertEqual(log["binary"], log["chains"]["binary"])
        self.assertEqual(log["stock"], log["ordinary"]["erased"])
        self.assertEqual(log["options"], verify.OPTIONS)
        expected = [(key, b, mode) for key in ("core", "math", "lua") for b in (0, 1)
                    for mode in (reversed(verify.OPTIONS) if b else verify.OPTIONS)]
        self.assertEqual([tuple(row[:3]) for row in log["rows"]], expected)
        outputs = {}
        for key, _, mode, pdf, proof, samples in log["rows"]:
            self.assertEqual(outputs.setdefault(key, (pdf, proof)), (pdf, proof))
            self.assertEqual(len(samples), 2)
            for wall, cpu, rss, reader, _ in samples:
                self.assertGreater(min(wall, cpu, rss), 0)
                if mode == "bulk":
                    self.assertEqual(reader[0][:2], [15385854, 217195])
                    self.assertEqual(reader[1], [21, 1018752])
                elif reader:
                    self.assertEqual(reader[0][:2], [15385854, 243547])
        cases = log["chains"]["cases"]
        for name, rows in cases.items():
            verify.chains.validate(name, rows, cases["initial"]["stock"]["pdf"])

    @unittest.skipUnless(platform.system() == "Linux" and platform.machine() == "x86_64"
                         and shutil.which("cc"), "Linux x86-64 reader test with a C compiler")
    def test_single_commit_and_end_of_run(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder)/"reader"
            subprocess.run(["cc", "-O2", "-I", verify.build.ROOT/"engine", "-x", "c", "-", "-o", exe],
                           check=True, input=PROBE, text=True)
            subprocess.run([exe, "0"], check=True)
            for n, reason in enumerate(["shape"]*2+["bounds"]*3+["commit"]*3, 1):
                with self.subTest(n=n):
                    run = subprocess.run([exe, str(n)], capture_output=True, text=True)
                    self.assertEqual((run.returncode, run.stdout), (73, "bulk-"+reason+"\n"))
