# SPDX-License-Identifier: GPL-2.0-or-later
"""Independent visibility controls for the four-file replay."""

import unittest

from tools import bench_field as field, session


class FieldEdits(unittest.TestCase):
    def test_real_edits_and_rollback(self):
        for profile in field.PROFILES:
            original = previous = field.original(profile)
            self.assertEqual(set(original), {"main.tex", "station.tex", "body.tex", "data.tex"})
            sequence = list(field.revisions(profile, 1, 30))
            self.assertEqual([phase for phase, *_ in sequence].count("runs"), 30)
            for phase, step, sources, expected in sequence:
                self.assertNotEqual(previous, sources)
                self.assertEqual(expected, "station-changed" if step == "dependency" else None)
                if step == "undo":
                    self.assertEqual(original, sources)
                if step in ("external", "reading"):
                    self.assertEqual([key for key in previous if previous[key] != sources[key]],
                                     ["data.tex"])
                if step == "dependency":
                    self.assertEqual([key for key in previous if previous[key] != sources[key]],
                                     ["station.tex"])
                previous = sources
            self.assertEqual(field.original(profile), original)

    def test_reject_stale_data_glyph_or_note(self):
        sources = field.original("cjk")
        aux = br"\newlabel{ledger}{{1}{2}{}{section.1}{}}"
        top = ("Morning at Otter Bend seven sandpipers The evening ledger is on page 2. "
               "At Marsh Gate the tide staff showed 47 centimetres. 清晨 ∇ 𝛁 北岸水面平静。")
        bottom = "Evening ledger Otter Bend five herons"
        def check(header):
            field.validate([{"words": header.split()}, {"words": bottom.split()}], aux, sources)
        check(top)
        for text in ("Marsh Gate", "47", "清晨", "𝛁", "∇", "北岸"):
            with self.subTest(text=text), self.assertRaisesRegex(RuntimeError, "Missing field"):
                check(top.replace(text, "other"))

    def test_modes_do_not_overlap(self):
        for name in ("cjk", "plot"):
            self.assertEqual(session.Session(None, "program", ".", field=name).args[-1],
                             "--field-" + name)
        with self.assertRaises(ValueError):
            session.Session(None, "program", ".", field="unknown")
        with self.assertRaises(ValueError):
            session.Session(None, "program", ".", field="plot", history=True)

    def test_hidden_or_replaced_local_dependency(self):
        sources = field.original("plot")
        files = [dict(name=key, scope="project", sha256=field.bench.sha(content))
                 for key, content in sources.items()]
        field.check_sources(sources, {"files": files})
        for bad in [files[1:], files + files[:1], [{**files[0], "sha256": "wrong"}, *files[1:]]]:
            with self.assertRaisesRegex(RuntimeError, "field input"):
                field.check_sources(sources, {"files": bad})

    def test_totals_charge_setup_warmups_and_fallback_once(self):
        def one(ms):
            return {"builds": {"retained": dict(ms=100, passes=1),
                               "session": dict(ms=ms, passes=2, attempt_ms=4)}}
        result = field.totals(dict(startup=dict(ms=50), cold=one(200), control=[one(130)],
                                   warmups=[one(20)], runs=[one(15)]))
        self.assertEqual(result["session"], dict(revisions=4, passes=8, ms=415))
        self.assertEqual(result["retained"], dict(revisions=4, passes=4, ms=400))
