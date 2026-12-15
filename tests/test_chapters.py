# SPDX-License-Identifier: GPL-2.0-or-later
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import chapter_replay as replay, check_chapters as controls, check_graph_edits, checked_editor


class Chapters(unittest.TestCase):
    def test_graph_propagates_and_cooldown_suppresses_costly_preparations(self):
        first = dict(labels={"out": "x.tex"}, targets={"out": "old"},
                     readers={"out": [dict(file="y.tex")]})
        after = dict(first, targets={"out": "new"})
        self.assertEqual(replay.affected(first, after, ["a.tex"]), ["a.tex", "y.tex"])
        self.assertEqual(replay.affected(first, first, ["a.tex"]), ["a.tex"])
        self.assertEqual(replay.affected(first, dict(first, targets={}, labels={}), []), ["y.tex"])
        with tempfile.TemporaryDirectory() as tmp:
            edit = checked_editor.Editor(Path(tmp) / "private", {}, "unused", {}, adaptive=True)
            edit.debt_ms = 5
            with patch.object(edit.state, "arm") as arm:
                for _ in range(3):
                    entry = {}
                    edit.prepare({}, None, entry)
                    self.assertEqual(entry["deferred"], "unrecovered-setup")
                arm.assert_not_called()
                edit.streak = 2
                edit.prepare({}, None, {})
                arm.assert_called_once()

    def test_many_unregistered_trees_and_independent_holdout(self):
        for seed in range(20):
            edits = dict(check_graph_edits.trace(seed))
            self.assertTrue(all(replay.layout(files) for files in edits.values()))
            self.assertEqual(replay.decline(edits["add"], edits["reorder"]), "input-order-changed")
            self.assertEqual(edits["seed"], edits["undo"])
        self.assertTrue(all(replay.layout(files) for _, files in check_graph_edits.held_out()))

    def test_crlf_indexes_keep_original_revision_and_unsafe_commands_decline(self):
        seed = self.seed
        win = {**seed, "body.tex": seed["body.tex"].replace(b"\n", b"\r\n"),
               "clay.tex": (br"\refstepcounter{equation}\label{test:a}\ref{test:a}\pageref{test:a}"
                            br"$\sqrt{1+\frac{\alpha}{x_1}}$" + b"\r\n")}
        self.assertEqual(replay.graph(seed), replay.graph(win))
        self.assertEqual(replay.decline(seed, win), "input-order-changed")
        self.assertNotEqual(replay.edits.identify(win)["revision"], replay.edits.identify(seed)["revision"])
        self.assertIsNone(replay.graph({**win, "body.tex": win["body.tex"][:-1]}))
        for bad in (br"\ref{Invalid}", br"\label{a b}", br"\refstepcounter{section}",
                    br"$\sqrt{\time}$", br"$\alphax$", br"$a}$", br"$\sqrt{x$", br"$\frac^^5c$",
                    br"$\directlua{print(2)}$", br"\includegraphics{old.png}", b"$a\nb$"):
            with self.subTest(value=bad):
                self.assertIsNone(replay.graph({**win, "clay.tex": bad}))

    def test_reject_aux_macros_duplicates_and_truncation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            replay.replay.stage(path, self.seed)
            names = ("main.tex", "main.aux", "body.tex", "clay.tex", "salt-5.tex", "main.aux")
            (path / "main.fls").write_text("".join("INPUT " + n + "\n" for n in names))
            key = b"\\newlabel{test}{{1}{3}{}{}{}}\r\n"
            aux = b"\\relax \r\n" + key + b"\\gdef \\@abspage@last{3}\r\n"
            (path / "main.aux").write_bytes(aux)
            self.assertTrue(replay.trusted_seed(path, self.seed))
            (path / "main.aux").write_bytes(aux.replace(b"{}{}{}", b"{}{equation.1}{}"))
            self.assertTrue(replay.trusted_seed(path, self.seed))
            for bad in (aux[:-1], aux.replace(key, key*2), aux.replace(b"test", br"\input"),
                        aux.replace(b"{}{}{}", b"{}{equation.2}{}"),
                        aux.replace(b"{3}", b"{-3}"), aux.replace(b" \r", b"\t\r")):
                (path / "main.aux").write_bytes(bad)
                self.assertFalse(replay.trusted_seed(path, self.seed))

    def test_nested_math_changes_without_registered_names_or_sentences(self):
        a = {"main.tex": replay.CJK + replay.START, "body.tex": b"\\input{ledger.tex}\n",
             "ledger.tex": b"\\input{bay.tex}\n\\input{rocks.tex}\n",
             "bay.tex": "在第 $i$ 段计数。\n".encode(), "rocks.tex": br"\[n_1+n_2=7\]"}
        self.assertEqual(replay.graph(a), ["ledger.tex", "bay.tex", "rocks.tex"])
        self.assertIsNone(replay.decline(a, {**a, "bay.tex": "总数为 $x^2+1$。".encode()}))
        for text in (br"$\directlua{print(3)}$", br"\def\x{2}", br"\time", br"\randomseed",
                     br"\sffamily", br"$x^^5cy$", b"$x", b"$$1$$", b"\xff", b"a\0", b"%"):
            with self.subTest(text=text):
                self.assertEqual(replay.decline(a, {**a, "bay.tex": text}), "outside-grammar")
        for name, value in (("ledger.tex", b"\\input{ledger.tex}"), ("bay.tex", b"\\input{rocks.tex}"),
                            ("rocks.tex", b"\\input{missing.tex}")):
            self.assertIsNone(replay.graph({**a, name: value}))
        moved = {**a, "ledger.tex": b"\\input{rocks.tex}\n\\input{bay.tex}\n"}
        self.assertEqual(replay.decline(a, moved), "input-order-changed")
        self.assertEqual(replay.decline(a, {**a, "ctex.sty": b""}), "lookup-set-changed")

    def test_nested_order_and_glyph_corruption_rejected(self):
        good = dict(local_order=["a.tex", "b.tex"], glyphs=["same ink"])
        for wrong in (dict(good, glyphs=["different glyph"]), dict(good, local_order=["b.tex", "a.tex"])):
            builds = dict(clean=good, retained=good, session=wrong)
            with patch.object(replay.replay, "compare"), self.assertRaises(ValueError):
                replay.compare(dict(builds=builds, source_sha256=["a.tex", "b.tex"]), {}, {})

    def test_nesting_budget(self):
        files = {"main.tex": replay.MAIN + replay.START, "body.tex": b"\\input{ch0.tex}"}
        for i in range(8):
            files[f"ch{i}.tex"] = f"\\input{{ch{i+1}.tex}}".encode()
        self.assertIsNone(replay.graph({**files, "ch8.tex": b"end"}))
        self.assertTrue(replay.graph({**files, "ch7.tex": b"end"}))

    def setUp(self):
        self.seed = controls.article({"clay.tex": b"One.\n", "salt-5.tex": b"Two.\n"})

    def test_new_project_is_not_a_fixture_hash(self):
        self.assertEqual(replay.graph(self.seed), ["clay.tex", "salt-5.tex"])
        self.assertIsNone(replay.decline(self.seed, {**self.seed, "clay.tex": b"Unseen.\n\nDawn."}))
        for text in (b"^^5c", b"x%y", b"~", b"x\ry", br"\directlua{}", br"\time", b""):
            with self.subTest(text=text):
                late = {**self.seed, "clay.tex": text}
                self.assertEqual(replay.decline(self.seed, late), "outside-grammar")
                self.assertEqual(replay.decline(late, self.seed), "outside-grammar")

    def test_graph_and_lookup_order(self):
        self.assertEqual(replay.decline(self.seed, {**self.seed, "ifthen.sty": b"x"}), "lookup-set-changed")
        changed = controls.article({"salt-5.tex": b"Two.\n", "clay.tex": b"One.\n"})
        self.assertEqual(replay.decline(self.seed, changed), "input-order-changed")
        self.assertIsNone(replay.graph({**self.seed, "body.tex": self.seed["body.tex"] * 2}))
        for name in ("../bad.tex", "a/b.tex", ".tex", "bad.tex\n", "main.aux"):
            with self.assertRaisesRegex(ValueError, "flat"):
                replay.graph({**self.seed, name: b"unexpected"})

    def test_unknown_aux_and_reordered_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            replay.replay.stage(root, self.seed)
            tape = "INPUT ./main.tex\nINPUT main.aux\nINPUT body.tex\nINPUT clay.tex\nINPUT salt-5.tex\nINPUT main.aux"
            (root / "main.fls").write_text(tape)
            (root / "main.aux").write_bytes(b"\\relax \n\\gdef \\@abspage@last{2}\n")
            self.assertTrue(replay.trusted_seed(root, self.seed))
            (root / "main.fls").write_text(tape.replace("salt-5", "clay"))
            self.assertFalse(replay.trusted_seed(root, self.seed))
            (root / "main.fls").write_text(tape)
            (root / "main.aux").write_bytes(b"\\input{salt-5.tex}")
            self.assertFalse(replay.trusted_seed(root, self.seed))

    def test_unseen_effects_require_full_rebuild(self):
        seed = controls.notebook()
        changes = list(controls.revisions(seed, True))
        for label, files in changes[:4]:
            with self.subTest(label=label):
                self.assertIsNone(replay.decline(seed, files))
        for label, files in changes[4:]:
            with self.subTest(label=label):
                self.assertIsNotNone(replay.decline(seed, files))

    def test_command_input_changes_only_the_main_open_position(self):
        files = [dict(name=name, scope="project" if name == "main.tex" else "texmf", kind=kind)
                 for name, kind in (("base.fmt", "format"), ("main.tex", "macro"), ("one.lua", "macro"),
                                    ("two.lua", "macro"), ("article.cls", "macro"))]
        base = dict(files=files, log_fonts=[6], recorder_order=[0, 1, 2, 3, 4])
        controls.command_order(base, dict(base, recorder_order=[0, 2, 3, 1, 4]))
        for order in ([0, 3, 2, 1, 4], [0, 2, 1, 4], [0, 2, 3, 4, 1]):
            with self.assertRaisesRegex(ValueError, "order"):
                controls.command_order(base, dict(base, recorder_order=order))

    def test_linux_guards_apply_before_any_request(self):
        worker = replay.session.Session("stub", "test", None, chapters=True)
        self.assertEqual(worker.args[-1], "--chapters")
        with self.assertRaises(ValueError):
            replay.session.Session("stub", "test", None, chapters=True, field="plot")
        with patch.object(replay.session, "require_worker"):
            worker.process = object()
            worker.environment = {**replay.bench.ENV, "PROJECT_TEST": "stale"}
            with self.assertRaisesRegex(replay.session.Declined, "environment-changed"):
                worker.submit()
            worker.inflight = True
            with self.assertRaisesRegex(replay.session.Declined, "busy"):
                worker.submit()
