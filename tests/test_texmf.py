# SPDX-License-Identifier: GPL-2.0-or-later
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
from statistics import mean, median
import tempfile
import unittest
from unittest.mock import patch

from tools import check_texmf as audit, texmf_results as stats, texmf_trees as trees


class IndexStudyTests(unittest.TestCase):
    def test_balanced_index_rotation_and_screen(self):
        for batch in (0, 1):
            orders = stats.orders(batch)
            for i in range(5):
                self.assertEqual(Counter(x[i] for x, _ in orders), dict.fromkeys(stats.ARMS, 2))
            for x, y in orders:
                self.assertEqual(x, y[::-1])
                self.assertEqual(set(x), set(stats.ARMS))
        self.assertNotEqual(stats.orders(0), stats.orders(1))

        def screening(n=7, edit=80, noise=3, mismatch=False):
            t = dict(A=[100]*2, A2=[100-noise]*2, R=[100]*2, B=[80, edit])
            return stats.screen([[t, t]]*n, mismatch)[0]

        self.assertTrue(screening())
        self.assertFalse(screening(n=6))
        self.assertFalse(screening(edit=95, noise=0))
        self.assertFalse(screening(noise=10))
        self.assertFalse(screening(mismatch=True))

    def test_equal_weight_and_slower_tail(self):
        def pair(delta):
            def trials(t):
                return [[t*1000000, "identical", [10, 12, None]]]*2
            return {"R": trials(10), "B": trials(10-delta)}
        blocks = {"slow": [pair(-1)]*4, "fast": [pair(1), pair(3), pair(5)]}
        c = stats.comparison(blocks, "R", "B", 0)
        self.assertEqual([c[k] for k in ("projects", "pairs", "ms", "percent", "slower")],
                         [2, 7, 1, 10, 4])
        self.assertEqual(c["ci"], [-1, 3])
        self.assertIsNone(stats.arm_summary(blocks, "B", 0)["tail_ms"])
        self.assertEqual(stats.payback(1000001, 1), 2)
        self.assertIsNone(stats.payback(10, 0))

    def test_same_filename_must_retain_source_and_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            f = Path(directory)/"shared.lua"
            f.write_bytes(b"return 1")
            fixture = trees.Trees.__new__(trees.Trees)
            fixture.catalog = {str(i)+"/"+f.name: ("file", 8, trees.native.sha(f)) for i in (0, 1)}
            a, b = [fixture.checked(i, Path(f.name), f) for i in (0, 1)]
            self.assertNotEqual(a, b)
            f.write_bytes(b"return 2")
            with self.assertRaisesRegex(ValueError, "resource"):
                fixture.checked(0, Path(f.name), f)

    def test_success_exit_without_database_replacement_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory).resolve()
            target = work/"copy"
            target.mkdir()
            (target/"ls-R").write_bytes(b"% ls-R\n")
            with patch.object(trees.shutil, "which", return_value="mktexlsr"), \
                    patch.object(trees.native, "sha", return_value=trees.MK), \
                    patch.object(trees.subprocess, "run") as run:
                run.return_value.stderr = b""
                with self.assertRaisesRegex(ValueError, "not replaced"):
                    trees.index([target], work, {"PATH": ""})
                run.assert_called_once()

    def test_external_order_and_direct_paths_cannot_silently_change(self):
        row = dict(mode="R", role="R", block=0, revision="v", pages=1, visual="pixels",
                   samples=[{"order": ["resources", "sequence", 10, 2, 1]}],
                   resources="a", raw_resources="b", generated={}, warnings=[])
        refs, checks, selected = [deepcopy(row)], {}, [None]
        audit.verify_selection([row], 0, refs, checks, selected)
        for field in ("order", "direct", "priority", "pixels", "aux"):
            other = deepcopy(row)
            other.update(mode="B", role="B")
            if field == "order":
                other["samples"][0]["order"][1] = "swapped"
            elif field == "direct":
                other["samples"][0]["order"][-1] = 0
            elif field == "priority":
                other["raw_resources"] = "changed"
            elif field == "pixels":
                other["visual"] = "changed"
            else:
                other["generated"] = {"main.aux": "changed"}
            with self.subTest(field=field), self.assertRaises(ValueError):
                audit.verify_selection([other], 0, refs, checks, selected)


class IndexEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(audit.DATA.read_text())

    def test_indexed_trees_keep_every_project_and_revision(self):
        blocks = audit.validate(self.data)
        self.assertEqual(len(blocks), 9)
        self.assertEqual([p["id"] for p in self.data["projects"] if "stop" in p], ["xiaoshan"])
        for i in (0, 1):
            deltas = [median(t["R"][i][0]-t["B"][i][0] for t in runs) for runs in blocks.values()]
            result = stats.comparison(blocks, "R", "B", i)
            self.assertAlmostEqual(result["ms"], mean(deltas)/1e6)
            self.assertEqual(result["projects"], len(deltas))

    def test_incomplete_comparisons_and_changed_outcomes_are_rejected(self):
        for field in ("stop", "order", "revision", "screen", "pass", "diff", "mixed", "tail",
                      "probe", "control", "private"):
            data = deepcopy(self.data)
            item = data["projects"][0]
            first = item["blocks"][0][0][1]
            if field == "stop":
                data["projects"].pop(3)
            elif field == "order":
                item["blocks"][0].reverse()
            elif field == "revision":
                item["revisions"].reverse()
            elif field == "screen":
                data["screen"][0][0] += 1
            elif field == "pass":
                first.pop()
            elif field == "diff":
                first[1] = "other"
            elif field == "mixed":
                first[2] = data["probe"][0][2]
            elif field == "tail":
                first[2][2] = first[0]+1
            elif field == "probe":
                data["probe"][0][2][2] = 1
            elif field == "control":
                data["controls"]["stale"][1] = "tree"
            else:
                item["path"] = "unexpected"
            with self.subTest(field=field), self.assertRaises(ValueError):
                audit.validate(data)
