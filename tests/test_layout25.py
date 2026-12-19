# SPDX-License-Identifier: GPL-2.0-or-later
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import unittest

from tools import study25, verify_layout25

# These are condition tests of the real header, not native ARM builds.
PROBE = r"""
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <sys/stat.h>
#include <errno.h>
#define crc32(seed,data,bytes) 0
#ifdef OTHER_ARCH
#undef __x86_64__
#endif
#ifdef WRONG_WORD
typedef uint32_t smemory_word;
#else
typedef uint64_t smemory_word;
#endif
typedef uint64_t sa_tree_item;
#define LOWPART 128
#define NV_LAYOUT_OWNER
#define NV_DATA_CRC 0
#define NV_RUN_CRC 0
static int ini_version, ready_already = 314159;
static void nv_bad_format(const char *reason) { puts(reason); exit(73); }
#include "layout.h"
const uint32_t nv_runs24[2][NV_RUNS] = {{0x04000001}, {2}};
const unsigned char nv_native24[NV_NATIVE] = {0};
int main(int argc, char **argv) {
#ifdef CONSUME
    nv_layout_active = 1;
    nv_left = 2;
    if (nv_layout_take(4, 1, 1) != nv_native24) return 2;
    if (!strcmp(argv[1],"shape")) nv_layout_take(1, 1, 1);
    if (!strcmp(argv[1],"bounds")) {
        nv_offset = NV_NATIVE - 1;
        nv_layout_take(4, 1, 1);
    }
    nv_layout_close();
    return 3;
#else
    return nv_layout_open(-1,0) || nv_layout_active;
#endif
}
"""


class Layout(unittest.TestCase):
    def test_population(self):
        plan, cases = study25.inputs()
        self.assertEqual([k for k, v in cases.items() if not v["failed"]], plan["qualified"])
        self.assertEqual({k: v["failed"] for k, v in cases.items() if v["failed"]}, plan["rejected"])
        self.assertEqual(plan["replication"], study25.check.frozen_record()["warm"])
        for field in ("factorial", "tail", "empty", "replication"):
            self.assertTrue(set(plan[field]) <= set(plan["qualified"]))
            self.assertEqual(len(plan[field]), len(set(plan[field])))
        self.assertFalse(set(cases) & set(plan["holdout"]))

    def test_independent_decoders(self):
        ok = dict(exit=0, pdf="same", ns=100, layout=None, inflate=[], messages=[])
        bad = dict(ok, exit=1, pdf=None, messages=["NovaTeX format rejected unconsumed-data"])
        def fallback(row):
            return dict(row, messages=["NovaTeX layout fallback source", *row["messages"]])
        rows = dict(stock=ok, N=fallback(ok), Z=bad, NZ=fallback(bad))
        verify_layout25.validate("extra-word", rows, "same")
        for key, wrong in (("N", fallback(bad)), ("N", dict(fallback(ok), layout=[1])),
                           ("NZ", fallback(ok)), ("NZ", bad), ("N", dict(fallback(ok), pdf="stale"))):
            with self.subTest(key=key), self.assertRaises((ValueError, RuntimeError)):
                verify_layout25.validate("extra-word", rows | {key: wrong}, "same")

    def test_installed_decoder_outcomes(self):
        record = study25.source.read(study25.source.DATA/"chains25.json",
                                     "9ecb0ecbbb0b6076ebd8bdcdba72b1198cf2119d08a61edc1b2309ec2410b770")
        self.assertEqual(record["ordinary"]["binary"], study25.check.frozen_record()["builds"]["current"])
        self.assertEqual(record["binary"], study25.check.frozen_record()["binary"])
        for name, rows in record["cases"].items():
            verify_layout25.validate(name, rows, record["cases"]["initial"]["stock"]["pdf"])
        self.assertEqual([r["exit"] for r in record["cases"]["extra-word"].values()], [0, 0, 1, 1])
        self.assertEqual([r["exit"] for r in record["cases"]["lost-trailer"].values()], [0]*4)

    @unittest.skipUnless(platform.system() == "Linux" and platform.machine() == "x86_64"
                         and shutil.which("cc"), "Linux x86-64 header test with a C compiler")
    def test_abi_and_after_first_consumption(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/"check"
            for mode in ("OTHER_ARCH", "WORDS_BIGENDIAN", "WRONG_WORD", "NO_DUMP_SHARE", "CONSUME"):
                with self.subTest(mode=mode):
                    subprocess.run(["cc", "-O2", "-D"+mode, "-I", root/"engine", "-x", "c", "-",
                                    "-o", exe], input=PROBE, text=True, check=True)
                    if mode != "CONSUME":
                        run = subprocess.run([exe], env=dict(os.environ, NOVATEX_LAYOUT="1"),
                                             capture_output=True, check=True)
                        self.assertEqual(run.stderr, b"NovaTeX layout fallback abi\n")
                    else:
                        for reason in ("shape", "bounds", "incomplete"):
                            run = subprocess.run([exe, reason], capture_output=True, text=True)
                            self.assertEqual((run.returncode, run.stdout, run.stderr),
                                             (73, "layout-"+reason+"\n", ""))
