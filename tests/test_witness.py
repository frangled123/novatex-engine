# SPDX-License-Identifier: GPL-2.0-or-later
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools import continuation, source_effects, verify_witness, witness


class SourceTests(unittest.TestCase):
    def test_complete_words_and_ordinary_symbols(self):
        for case in (br"\times \LuaTeX \timeline \writes \ready \readers \yearbook",
                     br"\\directlua \\time \%a % \time", br"\\% \time", br"\tim% e",
                     b"% \\directlua{} ^^M\r\n\\times", br"\times_2"):
            with self.subTest(case=case):
                self.assertIsNone(source_effects.unsafe(case))
        for case in (br"\time1", br"\time_", br"\time@", br"\directlua{}", br"\write18",
                     br"\% \time", br"\\\directlua", br"\time% ignore", br"\csname t\endcsname",
                     br"\let\when=\time", br"\catcode33=13", br"\catcodetable12",
                     br"\pdfextension literal", br"\sys_rand_seed:", br"\readline", br"\everyjob{}",
                     br"\normaldeviate", br"\randomseed", br"\lateluafunction", br"\inputlineno",
                     br"\file_get:nnN", br"\char_set_catcode_active:N", br"\string\directlua"):
            with self.subTest(case=case):
                self.assertTrue(source_effects.unsafe(case))
        self.assertTrue(continuation.EFFECTS.search(br"\times"))

    def test_verbatim_is_not_a_blind_erase(self):
        block = b"\\begin{verbatim}\r\n\\directlua{} \\everyjob ^^5c\r\n\\end{verbatim}\r\n"
        for case in (block + br"\times", br"\verb!^^5ctime!", br"\verb*|\directlua|",
                     br"\verb+%+ %\time", br"\verb!^^! \LuaTeX"):
            with self.subTest(case=case):
                self.assertIsNone(source_effects.unsafe(case))
        for case in (block+br"\time", block[:-4], block.rstrip()+br"\time",
                     br"\verb|a|\time", br"\verb%^^%", br"\verb^!^", br"\verb|bad",
                     br"\verb|^^|\^^74ime", br"\^^74ime", br"\ti^^6de", br"^^5cwrite",
                     br"{\verb|\directlua|}", br"\verb|a| \def\verb{B}", br"\let\begin\a",
                     br"\renewcommand*{\verb}{x}", br"\renewenvironment{verbatim}{x}{y}",
                     b"\\x{\\begin{verbatim}\n\\time\n\\end{verbatim}}"):
            with self.subTest(case=case):
                self.assertTrue(source_effects.unsafe(case))


class WitnessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root/"build.json").write_text('{"audit": true}')
        self.runner = witness.Reviewed(self.root, "stock")

    def test_loader_decision_is_independent(self):
        cmd = ["candidate", "main.tex"]
        for runner, expected in ((self.runner, "candidate"),
                                 (witness.Reviewed(self.root, "stock", inflate=False), "stock"),
                                 (witness.Witness(self.root, "stock", inflate=True), "stock")):
            for reason in ("dynamic", "unknown-output", "empty-or-open-cache"):
                self.assertEqual(runner.full_engine(cmd, reason), expected)
            for reason in ("unreviewed", "watch-unavailable", "non-private", "open-input-set"):
                self.assertEqual(runner.full_engine(cmd, reason), "stock")
        self.assertFalse(self.runner.bodies)
        self.assertEqual(witness.Witness(self.root, "stock").preflight(None, None, None, None), "unreviewed")
        for extension in ("cls", "sty", "def", "ltx"):
            files = {"extra."+extension: br"\DeclareOption{xx}{}"}
            self.assertEqual(self.runner.preflight(self.root, {}, "main.tex", files), "local-package")

    def test_deny_cancels_future_saves_and_source_is_bound(self):
        r = self.runner
        r.channel = Mock()
        r.local, r.denied = {(2, 17): "child.tex"}, None
        msgs = [["SOURCE", "2", "17"], ["SOURCE", "1", "17"],
                ["DENY", "lua-file"], ["SAVE", "1"]]
        with patch.object(continuation.Startup, "receive", side_effect=msgs):
            for answer in (b"Y", b"N"):
                self.assertEqual(r.receive()[0], "SOURCE")
                r.channel.sendall.assert_called_with(answer)
            with self.assertRaisesRegex(ValueError, "Save after"):
                r.receive()
            self.assertEqual(r.denied, "lua-file")

    def test_no_second_decode_on_resumed_workers(self):
        good = dict(loader="inherited", resume=1, boundary={"pos": 10})
        verify_witness.counters(good)
        for change in (dict(inflate=[1]), dict(resume=0), dict(loader="fresh"), dict(arena={}),
                       dict(events={}, candidate=False), dict(boundary=None)):
            with self.assertRaises(ValueError):
                verify_witness.counters(good | change)
