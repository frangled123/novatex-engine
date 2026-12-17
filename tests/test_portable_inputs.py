# SPDX-License-Identifier: GPL-2.0-or-later
"""Fault injection around the same publication boundary used by the installed CLI."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import bench, check_stable as stable, novatex_cli as cli, novatex_state as state


class PortableInputs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "field notes"
        self.entry = self.root / "main.tex"

    def admit(self, files):
        stable.stage(self.root, files)
        return state.admitted(self.root, self.entry, cli.snapshot(self.root, "main"))

    def test_portable_math_profile_is_independent_of_document_names(self):
        files = stable.echo(23)
        self.assertTrue(self.admit(files))
        name = "data/echo.tex"
        other = "units/公式.tex"
        renamed = {"main.tex": files["main.tex"].replace(name.encode(), other.encode()),
                   other: r"\section{角度}取圆周率 \(\pi\) 计算。".encode()}
        self.assertTrue(self.admit(renamed))
        for text in (br"\(\directlua{}\)", br"\[\write1{out}\]", br"\(\timesextra\)",
                     br"\input{again.tex}", br"\catcode", br"\(\csname end\endcsname\)", b"% ^^5c"):
            with self.subTest(text=text):
                self.assertIsNone(self.admit({**renamed, other: text}))

    def test_profiles_and_uncertain_files_do_not_share_a_key(self):
        plain = br"\documentclass{article}\begin{document}OK\end{document}"
        other = stable.echo(20)["main.tex"].split(br"\begin{document}")[0]
        changed = plain.replace(br"\documentclass{article}", other)
        self.assertNotEqual(self.admit({"main.tex": plain}), self.admit({"main.tex": changed}))
        self.assertIsNone(self.admit({"main.tex": changed.replace(b"amsmath", b"other")}))
        self.assertIsNone(self.admit({"main.tex": changed, "ctexart.cls": b"local class"}))

    def test_optional_misses_with_and_without_placeholders(self):
        self.root.mkdir()
        names = ["article.cls", "西 岸.otf"]
        paths = [self.root / n for n in names]
        for p in paths:
            p.touch()
        for sep in (b"\n", b"\r\n"):
            for blanks in (0, 1, 2):
                data = names[0].encode() + sep*(blanks+1) + names[1].encode() + sep
                completed = subprocess.CompletedProcess([], 2, data, b"")
                self.assertEqual(state.lookup_paths(self.root, completed, 4), paths)

    def test_missing_or_malformed_probes_are_not_silently_dropped(self):
        self.root.mkdir()
        (self.root / "article.cls").touch()
        for data, code, issue in [(b"article.cls\n\n", 0, "lookup-miss-count"),
                                  (b"article.cls\n \n", 1, "lookup-path-unresolved"),
                                  (b"article.cls\nabsent.sty\n", 0, "lookup-path-unresolved"),
                                  (b"article.cls\n", 0, "lookup-too-few-results"),
                                  (b"article.cls", 0, "lookup-invalid-output"),
                                  (b"article.cls\n", 2, "lookup-exit")]:
            with self.subTest(issue=issue), self.assertRaisesRegex(state.Unobserved, issue):
                state.lookup_paths(self.root, subprocess.CompletedProcess([], code, data, b""), 2)

    def test_shadow_and_replacement_are_not_metadata_hits(self):
        self.admit(stable.echo(20))
        cls, font, fmt, tool = [self.base / n for n in ("article.cls", "reading.otf", "tex.fmt", "probe")]
        package = self.base / "p.sty"
        shadow = self.base / "earlier" / "p.sty"
        shadow.parent.mkdir()
        for p in (cls, font, fmt, tool, package, shadow):
            p.write_bytes(b"same")
        names = ("./main.tex", "data/echo.tex", fmt.as_posix(), package.as_posix())
        (self.root / "main.fls").write_bytes("".join("INPUT " + s + "\r\n" for s in names).encode())
        (self.root / "main.log").write_bytes(("<" + font.as_posix()[:-4] + "\r\n.otf>").encode())
        seen = [cls, package]

        def probe(*args, **kwargs):
            data = "".join(p.as_posix() + "\r\n" for p in seen)
            # Only the class and package match. -all may include a second package.
            return subprocess.CompletedProcess([], len(args[0])-3-2, data.encode(), b"")

        def proof():
            return tuple(state.resources(bench, self.root, self.entry, cli.snapshot(self.root, "main"),
                                         parallel=p) for p in (False, True))

        with patch.object(bench, "executable", return_value=str(tool)), patch.object(subprocess, "run", probe):
            expected = proof()
            seen.insert(1, shadow)
            self.assertTrue(all(a != b for a, b in zip(proof(), expected)))
            seen.pop(1)
            for p in (package, tool, font):
                stamp = p.stat()
                replacement = self.base / "swap"
                replacement.write_bytes(b"diff")
                os.replace(replacement, p)
                os.utime(p, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
                self.assertTrue(all(a != b for a, b in zip(proof(), expected)))
                p.write_bytes(b"same")
                self.assertEqual(proof(), expected)
            package.unlink()
            with self.assertRaisesRegex(state.Unobserved, "missing"):
                proof()


class Publication(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root, self.output = base / "input", base / "output"
        self.output.mkdir()
        self.entry = self.root / "main.tex"
        stable.stage(self.root, stable.project(20))
        self.args = SimpleNamespace(entry=self.entry, preview=True, native=False, audit=False,
                                    timeout=60, cancel_file=base / "cancel", overlap_checks=True)
        self.side = self.output / ".novatex"
        self.target = self.side / "preview.pdf"
        with patch.object(sys, "argv", [__file__]):
            self.session = state.Session(self.side)
        self.addCleanup(self.session.drop)
        self.manifest = dict(files=[], log_fonts=[])
        self.key = b"same"
        self.hook = lambda: None
        self.attempts = []

    def build(self, bench, engine, root, files, entry, folder, deadline, *, calls, retained,
              observe, **kwargs):
        folder.mkdir(exist_ok=retained is not None)
        stable.stage(folder, {p.as_posix(): (root / p).read_bytes() for p in files})
        pdf = folder / "main.pdf"
        self.attempts.append(retained is not None)
        pdf.write_bytes(str(len(self.attempts)).encode())
        aux = folder / "main.aux"
        aux.write_bytes(getattr(self, "aux_data", b"proof"))
        calls.append(dict(number=1))
        hashes = {"main.aux": state.sha(aux)}
        row = dict(manifest=self.manifest, pdf_sha256=state.sha(pdf), generated=hashes, aux=hashes,
                   pages=[{}], passes_ms=[100000], inspect_ms=1, warnings=[])
        if observe:
            row.update(observation=observe().result(), join_ms=0)
        return row, pdf

    def request(self):
        runtime = dict(tools={"lualatex": {}})

        def recheck(*args):
            self.hook()
            return runtime

        with patch.object(bench, "executable", return_value="original"), \
                patch.object(bench.measurements, "tex_inputs", return_value=self.manifest), \
                patch.object(cli, "build", self.build), patch.object(cli, "check_runtime", recheck), \
                patch.object(state, "resources", return_value=self.key):
            return cli.compile_entry(bench, self.args, runtime, self.root, self.output, self.session)

    def test_post_pass_change_discards_attempt_and_rebuilds(self):
        self.request()
        self.assertFalse(self.request()["calls"])
        stable.stage(self.root, stable.project(21))
        with patch.object(self.session, "evidence", side_effect=[self.key, b"changed"]):
            row = self.request()
        self.assertEqual(row["reason"], "post-pass-evidence")
        self.assertEqual(self.attempts, [False, True, False])
        self.assertEqual(len(row["calls"]), 2)
        self.assertEqual(self.target.read_bytes(), b"3")
        self.assertIsNone(self.session.saved)

    def test_layout_discards_new_tree_on_late_search_change(self):
        self.session.layout_aux = True
        self.aux_data = b"\\relax \n\\gdef \\@abspage@last{3}\n"
        self.request()
        previous = self.session.saved["folder"]
        self.entry.write_bytes(self.entry.read_bytes().replace(br"\begin", br"\setlength{\parskip}{4pt}\begin"))
        with patch.object(self.session, "evidence", side_effect=[self.key, b"changed"]):
            row = self.request()
        self.assertEqual((row["layout_aux"], row["reason"]), ("discarded", "post-pass-evidence"))
        self.assertEqual((row["discarded_calls"], self.attempts), (1, [False, True, False]))
        self.assertFalse(previous.exists())
        self.assertEqual(self.target.read_bytes(), b"3")
        self.assertIsNone(self.session.saved)

    def test_layout_never_uses_unrecognised_old_output(self):
        self.session.layout_aux = True
        self.request()
        self.entry.write_bytes(self.entry.read_bytes().replace(br"\begin", br"\setlength{\parskip}{1em}\begin"))
        row = self.request()
        self.assertEqual((row["reason"], row["evidence_issue"]), ("unsafe-aux", "unsafe-aux"))
        self.assertEqual(self.attempts, [False, False])
        self.assertIsNone(self.session.saved)

    def test_corrupt_tree_and_draft_require_cold_builds(self):
        self.request()
        (self.session.saved["folder"] / "main.aux").write_bytes(b"other")
        self.assertEqual(self.request()["reason"], "private-state-changed")
        self.target.write_bytes(b"not a draft")
        self.assertEqual(self.request()["reason"], "draft-changed")
        self.assertEqual(self.attempts, [False]*3)

    def test_failure_during_final_checks_preserves_previous_pdf(self):
        self.request()
        original = self.target.read_bytes()
        for failure in ("cancel", "timeout", "source", "private"):
            with self.subTest(failure=failure):
                def interrupt():
                    if failure == "cancel":
                        self.args.cancel_file.touch()
                    elif failure == "timeout":
                        raise subprocess.TimeoutExpired("version", 15)
                    elif failure == "source":
                        self.entry.write_bytes(b"replaced")
                    else:
                        (self.session.saved["folder"] / "main.aux").write_bytes(b"changed")

                stable.stage(self.root, stable.project(21))
                self.hook = interrupt
                with self.assertRaises((RuntimeError, subprocess.TimeoutExpired)):
                    self.request()
                self.assertEqual(self.target.read_bytes(), original)
                self.session.drop()  # serve() retires failed requests
                self.args.cancel_file.unlink(missing_ok=True)
        self.hook = lambda: None
        self.assertEqual(self.request()["decision"], "cold")
        self.assertNotEqual(self.target.read_bytes(), original)
