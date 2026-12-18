# SPDX-License-Identifier: GPL-2.0-or-later
import copy
from pathlib import Path
import unittest
from unittest.mock import patch

from tools import arena_results as results, arena_benchmark as experiment


class ArenaResultsTests(unittest.TestCase):
    def test_receipts_follow_project_revision_and_block(self):
        root = Path(__file__).resolve().parents[1]/"benchmarks/general"
        data = results.base.load(root/"arena.json")
        earlier = results.base.load(root/"frames.json")
        tables = ("warm", "cold", "repeats")
        self.assertEqual(sum(len(g["receipts"]) for t in tables for g in data[t]), 256)
        # Independent runs can have different timing, file IDs and path digests.
        data["repeats"][0]["references"][0][2] += 1
        data["repeats"][0]["references"][0][4] = "a"*64
        results.selection(data, earlier)
        for table in tables:
            group = data[table][0]
            def reject(change, both=True):
                g = copy.deepcopy(group)
                for i in ([0, len(g["references"])] if both else [0]):
                    change(g["receipts"][i])
                with self.assertRaises(ValueError):
                    results.selection(dict(data, **{table: [g, *data[table][1:]]}), earlier)

            for slot, bad in ((1, "f"*64), (2, ["lost"]), (3, ["abc"])):
                reject(lambda r: r.__setitem__(slot, bad))
            reject(lambda r: r.__setitem__(0, r[0][:16]+"G"*48))
            reject(lambda r: r[2].__setitem__(1, "x"*64))
            reject(lambda r: r[2].__setitem__(2, True))
            reject(lambda r: r[2].__setitem__(3, -1))
            reject(lambda r: r[2].__setitem__(4, r[2][2]+1))
            reject(lambda r: r[2].__setitem__(0, "d"*64), both=False)
            reject(lambda r: r[3].reverse())
            reject(lambda r: r[3].extend(r[3]))
        a, b = data["warm"][0]["receipts"][:2]
        a[1], b[1] = b[1], a[1]
        with self.assertRaises(ValueError):
            results.selection(data, earlier)

    def test_same_engine_toggles_keep_distinct_controls(self):
        legacy, frames, current, erased = map(Path, ("old", "frames", "current", "erased"))
        stock = {"stock": "reference"}
        class Stack:
            def enter_context(self, obj):
                return obj
        def choose(arm):
            return experiment.start(arm, Stack(), stock, (legacy, frames, current, erased))
        with patch.object(experiment.delivery.cp, "Startup", side_effect=lambda d, _, bodies: (d, bodies)):
            self.assertEqual(choose("newAB"), (current, (current, False)))
            self.assertEqual(choose("ABK"), (current, (current, True)))
            self.assertEqual(choose("ABFSD"), (frames, (frames, True)))
        self.assertEqual(choose("erased"), (erased, None))
        self.assertEqual(choose("off"), (current, None))
        for arm in ("K", "Z", "KZ", "FSD"):
            directory, execute = choose(arm)
            self.assertEqual(directory, frames if arm == "FSD" else current)
            with patch.object(experiment.v.study, "execute", return_value=({}, b"", 0)) as run:
                execute([], None, {}, "main", {})
            env = run.call_args[0][2]
            self.assertEqual("NOVATEX_INFLATE" in env, "Z" in arm)
            self.assertEqual("NOVATEX_TOKEN_BODIES" in env, arm != "Z")
            self.assertEqual("NOVATEX_FRAME_MODE" in env, arm == "FSD")

    def test_restored_stream_is_not_another_decompression(self):
        d = dict.fromkeys(results.COUNTERS, 1)
        d.update(calls=9, simple=7, reads=5, attempted=6, live_slots=0)
        group = dict(failed=False, audit=[["edit", "revision", 2, "pdf", "proof",
                                           [["B", 1, 0, 1, 5, [7, 1, 0, 2, 1, 2], None]]]],
                     activity=[[list(d.values()), None]])
        results.check_activity(group)
        for changed in ([], [None], [[list(d.values()), [5582697, 15385854, 1235926, 9217136]]],
                        [[list(dict(d, calls=8).values()), None]]):
            with self.assertRaises(ValueError):
                results.check_activity(dict(group, activity=changed))

    def test_measured_arena_sessions_keep_their_pairing(self):
        root = Path(__file__).resolve().parents[1]/"benchmarks/general"
        data = results.base.load(root/"arena.json")
        results.selection(data, results.base.load(root/"frames.json"))
        self.assertEqual(sum(bool(g["failed"]) for g in data["warm"]), 6)
        self.assertEqual(len(data["repeats"]), 5)
        for key in ("warm", "repeats"):
            first = next(g for g in data[key] if not g["failed"])
            for change in ("order", "time", "receipt", "release"):
                group = copy.deepcopy(first)
                if change == "order":
                    group["blocks"][1]["steps"][1].reverse()
                elif change == "time":
                    group["rounds_ns"][0][0] += group["blocks"][0]["steps"][0][0][2]
                elif change == "receipt":
                    group["receipts"].pop()
                else:
                    group["blocks"][0]["costs"][results.ARMS.index("ABK")][1] = 0
                with self.assertRaises(ValueError):
                    results.validate(dict(data, **{key: [group if g is first else g for g in data[key]]}))
        with self.assertRaises(ValueError):
            results.validate(dict(data, repeats=[]))
        with self.assertRaises(ValueError):
            results.validate(dict(data, excluded=[]))
        rejection, = copy.deepcopy(data["excluded"])
        rejection["attempts"][0]["outcome"] = "ok"
        with self.assertRaises(ValueError):
            results.validate(dict(data, excluded=[rejection]))
        rejection, = copy.deepcopy(data["excluded"])
        for r in rejection["diagnosis"]["rows"]:
            if r["arm"] == "stock":
                r["proof"] = "0"*64
        with self.assertRaises(ValueError):
            results.validate(dict(data, excluded=[rejection]))
        with self.assertRaises(ValueError):
            results.validate(dict(data, builds=dict(data["builds"], frames=data["builds"]["legacy"])))
