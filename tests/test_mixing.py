# SPDX-License-Identifier: GPL-2.0-or-later
import unittest

from tools import check_mixing as article


class Mixing(unittest.TestCase):
    def test_only_the_planned_sources_change(self):
        for size in ("short", "course", "stress"):
            seed, ruler, insert, restart, undo = [article.sources(size, s) for s in article.HISTORY]
            self.assertEqual(seed, undo)
            self.assertEqual(insert, restart)
            self.assertEqual([k for k in seed if seed[k] != ruler[k]], ["parameters.tex"])
            self.assertEqual([k for k in seed if ruler[k] != insert[k]],
                             ["check.tex" if size == "short" else "noise.tex"])
            self.assertEqual(set(seed), {"main.tex", "parameters.tex"} |
                             {article.UNITS[i-1] + ".tex" for i in article.plan(size)[0]})

    def test_long_edition_has_96_computed_sets_and_a_moving_contents_entry(self):
        seed, units = article.layout("stress", "first")
        changed, moved = article.layout("stress", "insert")
        self.assertEqual((len(seed), len(changed)), (104, 105))
        self.assertEqual((units[4], moved[4]), (54, 55))
        self.assertEqual(changed[-1], "set-8-12-106")
        self.assertEqual(changed[52], "insert-54")

    def test_drawing_edit_requires_a_visible_change_and_stable_glyphs(self):
        a = dict(pages=[dict(pixels=x) for x in ("a", "b", "c")], glyphs=[1, 2, 3])
        b = dict(a, pages=[dict(pixels=x) for x in ("a", "d", "c")])
        article.check_change("ruler", a, b)
        for bad in (a, dict(b, glyphs=[1, 3, 3])):
            with self.assertRaisesRegex(ValueError, "drawing-only"):
                article.check_change("ruler", a, bad)

    def test_matching_stale_links_are_rejected(self):
        first, last = [dict(target=dict(page=n)) for n in (2, 3)]
        pages = [dict(links=[first, last]), dict(links=[last]), dict(links=[first, last])]
        cards = ["unit-1-2", "unit-8-3"]
        article.destinations([first, last], pages, [2, 3], cards)
        with self.assertRaisesRegex(ValueError, "outline"):
            article.destinations([first, first], pages, [2, 3], cards)
        with self.assertRaisesRegex(ValueError, "final link"):
            article.destinations([first, last], [*pages, dict(links=[last])], [2, 3], [*cards, "set-8-1-4"])
        pages[1] = dict(links=[first])
        with self.assertRaisesRegex(ValueError, "chapter links"):
            article.destinations([first, last], pages, [2, 3], cards)

    def test_mismatched_receipt_and_painted_glyphs_fail(self):
        a = dict(pages=[], controls={}, glyphs=[], cards_sha256="ok", manifest_sha256="ok")
        for key in ("glyphs", "cards_sha256", "manifest_sha256"):
            self.assertEqual(article.compare(a, dict(a, **{key: "different"})), [key])
