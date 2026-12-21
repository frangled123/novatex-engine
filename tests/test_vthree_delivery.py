# SPDX-License-Identifier: GPL-2.0-or-later
from contextlib import redirect_stdout
import io
import json
import unittest

from tools import vthree_history as history, vthree_profile as profile, vthree_trials as timing


class Inputs(unittest.TestCase):
    def test_delivery_binds_executable_order_publication_and_clock(self):
        study = timing.study
        cases = study.f.read(study.f.DATA/"round25/audit25.json", "audit", False)["cases"]
        for label, keys in timing.prior.SETS.items():
            info = study.header(label, **timing.OPTIONS)
            data = history.held.source.read(history.BASE/(label+".json"), timing.PINS[label])

            def check(d):
                study.check(d, label, cases, info, keys, policies=study.bench.POLICY)

            check(data)
            for problem in ("prior", "timing", "order", "publication", "receipt", "drop"):
                altered = json.loads(json.dumps(data))
                group = altered["groups"][0]
                if problem == "prior":
                    altered["builds"]["predecessor"] = history.BINARY
                elif problem == "timing":
                    group["request_ns"][0] = 1
                elif problem == "order":
                    group["blocks"][1]["steps"][0].reverse()
                elif problem == "publication":
                    group["rounds"][0][2] = "0"*64
                elif problem == "receipt":
                    group["receipts"][0][3] = "0"*64
                else:
                    altered["groups"].pop()
                with self.subTest(series=label, problem=problem), self.assertRaises(ValueError):
                    check(altered)

    def test_replay_rejects_wrong_revisions_failures_and_deliveries(self):
        path = history.BASE/"history.json"
        data = history.held.source.read(path, history.FROZEN)
        self.assertEqual(history.review(data), dict(accepted=100, rejected=17, revisions=445,
                                                    passes=[942, 621, 621], byte_matches=445))
        for kind in ("reordered", "dropped", "changed_pdf", "fewer_passes", "reads", "reason", "location"):
            altered = json.loads(path.read_bytes())
            rows = altered["logbook"]["rows"]
            if kind == "reordered":
                rows.reverse()
            elif kind == "dropped":
                del altered["woodcuts"]
            elif kind == "changed_pdf":
                rows[0][6][0] = rows[1][6][0]
            elif kind == "fewer_passes":
                rows[0][6][2] -= 1
            elif kind == "reads":
                rows[0][6][1] = "0"*64
            elif kind == "reason":
                altered["xiaoshan"]["rows"][-1][-1] = "unclassified"
            else:
                altered["contraction"]["locations"][1] = "bbox:68:88"
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                history.review(altered)

    def test_diagnostics_reject_cross_build_and_missing_samples(self):
        for extended in (False, True):
            name = "libc.json" if extended else "profile.json"
            path = history.BASE/name
            data = history.held.source.read(path, profile.PINS[extended])
            with redirect_stdout(io.StringIO()):
                profile.summarize(data)
            first = data["logbook"]
            for key in ("reference", "binary", "source", "probe", "revision"):
                old = first[key]
                first[key] = "a"*64
                with self.subTest(key=key), self.assertRaises(ValueError):
                    profile.summarize(data)
                first[key] = old
            first["run"]["samples"][0][2] += 1
            with self.assertRaises(ValueError):
                profile.summarize(data)

    def test_new_edit_vectors_and_members(self):
        specs = list(history.selected())
        self.assertEqual(len(specs), 23)
        self.assertEqual(sum(not s[4] for s in specs), 21)
        self.assertEqual(len(list(history.schedule())), 117)
        changed = set()
        for key, _, entry, trajectory, _, _ in specs:
            self.assertEqual(len(trajectory), 4)
            for (_, before), (_, after) in zip(trajectory, trajectory[1:]):
                self.assertIn(entry, before)
                self.assertEqual(before.keys(), after.keys())
                touched = [k for k in before if before[k] != after[k]]
                self.assertEqual(len(touched), 1, key)
                changed.update(touched)
        self.assertEqual(changed, {"main.tex", "rain.tex", "core.tex", "stencil.c"})

    def test_build_routing(self):
        info = timing.study.header("main", **timing.OPTIONS)
        self.assertEqual(info["predecessor_arms"], ["base30", "stream30"])
        self.assertEqual(info["builds"]["predecessor"], timing.prior.BINARY)
        self.assertNotEqual(info["builds"]["kernel"], timing.prior.BINARY)
        self.assertEqual(info["switches"]["off"], {})
        self.assertEqual(info["switches"]["base30"], info["switches"]["withdraw"])
        self.assertEqual(len(info["arms"]), 14)
        for level in history.build.LEVELS:
            self.assertEqual(info["switches"][level], dict(info["switches"]["bulk"], NOVATEX_V3=level))

    def test_hidden_aliases_and_gaps(self):
        raw = (b"NVLIB31 memmove=100 memcpy=100 strlen=200\n"
               b"NVPC31 2000 100 7 ab a0 af ? libc.so.6/@100 libc.so.6/@107 libc.so.6/@108\n")
        lookup = [160], [(160, 12, "call")]
        record, leaves = profile.decode(raw, lookup, {256: 264})
        self.assertEqual(record, [2000, 100, 7])
        self.assertEqual(leaves, {"engine/call": 2, "engine/?": 1, "?": 1,
                                  "libc.so.6/memcpy+memmove": 2, "libc.so.6/?": 1})
        for bad in (raw.replace(b"100 7", b"100 8"), raw+raw, raw.replace(b"2000", b"-2")):
            with self.assertRaises(ValueError):
                profile.decode(bad, lookup, {256: 264})
