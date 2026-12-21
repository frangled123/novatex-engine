# SPDX-License-Identifier: GPL-2.0-or-later
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools import verify_vthree as v3
from tools.native_controls import clean_controls

CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
ROOT = v3.build.kernel.ROOT
FROZEN = {
    "store": "a9ab8fc2d24f1d2252c79de8202422a71aeb43d966c0a38e50053daf0643d3ca",
    "plan": "31cd916fff43b2b44ff3ade5c1c22fab4096ca3c595e9fb68185cb476efe65d8",
}


def wire(tag, obj):
    return (tag+" "+" ".join(f"{k}={n}" for k, n in obj.items())+"\n").encode()


class VThree(unittest.TestCase):
    def test_receipts(self):
        for stage, digest in FROZEN.items():
            raw = (ROOT/f"benchmarks/general/round31/{stage}.json").read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), digest)
            report = json.loads(raw)
            self.assertTrue(report["complete"])
            self.assertEqual(report["interrupt"], [4, 4])
            self.assertEqual(len(report["errors"]), 4)
            rows = report["tests"]
            for k in ("pdf", "proof", "marks", "revision", "passes", "pages"):
                self.assertEqual(rows["life"][k], rows["again"][k])
            self.assertEqual(len(rows["life"]["marks"][0]), 4)
            for row in rows.values():
                self.assertEqual(len(row["counts"]), row["passes"] if report["audit"] else 0)
                for c in row["counts"]:
                    raw = wire("NVSTORE", {k: c[k] for k in v3.STORE_FIELDS})
                    if "plan" in c:
                        raw += wire("NVPLAN", c["plan"])
                    self.assertEqual(v3.counts(raw, report["level"]), c)

    def test_plan_accounting(self):
        rows = json.loads((ROOT/"benchmarks/general/round31/plan.json").read_bytes())["tests"]
        c = rows["reuse"]["counts"][0]
        p = c.pop("plan")
        for k in ("hits", "built", "plain", "slot", "body_words", "general", "negative", "table_bytes"):
            with self.subTest(k=k), self.assertRaises(ValueError):
                v3.counts(wire("NVSTORE", c)+wire("NVPLAN", dict(p, **{k: p[k]+1})), "plan")

    def test_corrupt_receipt(self):
        report = json.loads((ROOT/"benchmarks/general/round31/store.json").read_bytes())
        c = report["tests"]["life"]["counts"][0]
        for k in ("released", "popped", "fresh", "recycled", "blocks", "level", "extra"):
            with self.subTest(k=k), self.assertRaises(ValueError):
                v3.counts(wire("NVSTORE", dict(c, **{k: c.get(k, 0)+1})), "store")
        for bad in (dict(c, physical=0), dict(c, slot_bytes=1), dict(c, guard=-1)):
            with self.assertRaises(ValueError):
                v3.counts(wire("NVSTORE", bad), "store")

    @unittest.skipUnless(CC, "C compiler unavailable")
    def test_native(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(clean_controls, tmp)
        source = Path(__file__).with_name("vthree_control.c")
        for mode, extra in (("plain", []), ("audit", ["-DNVCP_AUDIT"])):
            binary = Path(tmp.name)/f"vthree-{mode}.exe"
            subprocess.run([CC, "-std=c11", "-O2", *extra, "-I", ROOT/"engine",
                            source, "-o", binary], check=True, timeout=60)
            subprocess.run([binary], cwd=tmp.name, check=True, timeout=30)
