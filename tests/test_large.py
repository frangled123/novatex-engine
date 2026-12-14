# SPDX-License-Identifier: GPL-2.0-or-later

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import check_large as large


class LargeProjects(unittest.TestCase):
    def test_only_the_external_input_changes(self):
        for case, (name, old, new) in large.CASES.items():
            before = large.sources(case, False)
            after = large.sources(case, True)
            self.assertEqual(before.keys(), after.keys())
            self.assertEqual([k for k in after if before[k] != after[k]], [name])
            self.assertEqual(before[name].replace(old, new), after[name])
            self.assertEqual(before, large.sources(case, False))

    def test_self_comparison_cannot_hide_wrong_toc_references_or_writes(self):
        pages = [{"words": ["Final page 7."]}] + [{"words": ["panel"]}] * 5 + [{"words": ["Terminal marker."]}]
        valid = {"aux": "\\newlabel{terminal}{{6}{7}{}{section.6}{}}\n",
                 "toc": "".join("\\contentsline {section}{title}{" + str(i) + "}{}%\n" for i in range(2, 8)),
                 "cards": "".join(f"card-{i}\n" for i in range(1, 7))}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for suffix, value in valid.items():
                (root / ("main." + suffix)).write_text(value)
            self.assertEqual(large.check_contents(root, "atlas", True, pages)["writes"], 6)
            for suffix, value in valid.items():
                path = root / ("main." + suffix)
                with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                    path.write_text(value + value)
                    large.check_contents(root, "atlas", True, pages)
                path.write_text(value)
            pages[0]["words"] = ["Final page 6."]
            with self.assertRaisesRegex(ValueError, "terminal"):
                large.check_contents(root, "atlas", True, pages)

    def test_changed_glyph_or_side_effect_is_an_error(self):
        row = dict(glyphs=["one"], cards_sha256="a", manifest_sha256="b", controls={})
        with patch.object(large.bench, "compare", return_value=[]):
            for key in row:
                pair = dict(reference=row, candidate={**row, key: "different"})
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                    large.compare("book", False, pair, dict.fromkeys(pair), None, {})

    def test_unchanged_graph_on_one_page_is_an_error(self):
        row = dict(glyphs=[], controls={}, cards_sha256="a", manifest_sha256="b",
                   pages=[{}, dict(pixels="ink", text="labels")])
        prior = {**row, "pages": [{"changed": True}, row["pages"][1]]}
        pair = dict(reference=row, candidate=row)
        with patch.object(large.bench, "compare", return_value=[]), self.assertRaisesRegex(ValueError, "drawing"):
            large.compare("atlas", True, pair, dict.fromkeys(pair), prior, {})
