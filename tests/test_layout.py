# SPDX-License-Identifier: GPL-2.0-or-later
"""Guard the paragraph-settings opt-in, portable auxiliary grammar and replay controls."""

import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import bench_layout as study, check_layout, novatex_cli as cli, novatex_state as state


class Layout(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.entry = self.root / "main.tex"

    def admit(self, files, *, enabled=True):
        study.bp.st.stage(self.root, files)
        return state.admitted(self.root, self.entry, cli.snapshot(self.root, "main"),
                              layout={} if enabled else None)

    def test_closed_static_profile_and_off_switch(self):
        files = check_layout.paper(20)
        self.assertIsNone(self.admit(files, enabled=False))
        self.assertTrue(self.admit(files))
        for style in (br"\setlength{\parindent}{0pt}", br"\setlength{\parskip}{1.25ex}",
                      br"\setlength{\parskip}{2mm}\setlength{\parindent}{1em}"):
            main = files["main.tex"].replace(br"\setlength{\parindent}{1em}", style)
            self.assertTrue(self.admit(dict(files, **{"main.tex": main})))
        for bad in (br"\parindent", br"\setlength{\textwidth}{1pt}", br"\input{old.aux}",
                    br"\setlength{\parskip}{\the\parindent}", br"\directlua{}", br"\usepackage{other}",
                    br"\setlength{\parskip}{1pt}\write1{X}", br"\setlength{\parskip}{^^31pt}"):
            main = files["main.tex"].replace(br"\setlength{\parindent}{1em}", bad)
            self.assertIsNone(self.admit({**files, "main.tex": main}), bad)
        for bad in (br"\directlua{}", br"\openout1=x", br"\write1{foo}", br"\csname input\endcsname"):
            self.assertFalse(self.admit({**files, "notes/c.tex": bad}))

    def test_sample_independence_and_negative_histories(self):
        for label, files in study.history("sundial"):
            self.assertTrue(self.admit(files), label)
            self.assertFalse(self.admit(files, enabled=False), label)
        _, files = next(study.history("holdout"))
        self.assertIsNone(self.admit(files))
        _, files = next(study.history("canopy"))
        self.assertIsNone(self.admit(files))

    def test_check_exact_source_before_using_the_profile(self):
        self.admit(check_layout.paper(20))
        snapshot = cli.snapshot(self.root, "main")
        (self.root / "notes/c.tex").write_bytes(b"Changed")
        with self.assertRaisesRegex(RuntimeError, "changed during layout"):
            state.admitted(self.root, self.entry, snapshot, layout={})

    def test_even_a_matching_digest_cannot_authorize_executable_tex(self):
        aux = self.entry.with_suffix(".aux")
        good = (b"\\relax \n" +
                r"\@writefile{toc}{\contentsline {section}{\numberline {1}A}{1}{}\protected@file@percent }".encode()
                + b"\n\\newlabel{start}{{1}{1}{}{section.1}{}}\n\\gdef \\@abspage@last{1}\n")
        for data in (good, good.replace(b"\n", b"\r\n")):
            aux.write_bytes(data)
            known = {aux.name: state.sha(aux)}
            self.assertEqual(state.layout_seed(self.root, self.entry, known), data)
            self.assertIsNone(state.layout_seed(self.root, self.entry, {**known, "main.out": "extra"}))
        for token in (br"\input x", br"\directlua{foo}", br"\write1{}", b"^^5c", b"%", b"\0", b"\xff"):
            for original in (b"A", b"start", b"section.1", b"@abspage@last"):
                aux.write_bytes(good.replace(original, token))
                self.assertIsNone(state.layout_seed(self.root, self.entry, {aux.name: state.sha(aux)}))
        aux.write_bytes(good.replace(b"start", b"other"))
        self.assertIsNone(state.layout_seed(self.root, self.entry, known))

    def test_no_layout_in_audit_or_delivery(self):
        for switches in ([], ["--full"], ["--preview"], ["--native"], ["--candidate", "other"],
                         ["--preview", "--stable-session", "--audit"]):
            with patch.object(sys, "argv", ["dev", "main.tex", "--output", "out", "--layout-aux", *switches]), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as err:
                cli.main()
            self.assertEqual(err.exception.code, 2)

    def test_identifier_diagnosis_is_limited_to_the_xref_dictionary(self):
        ids = b"<" + b"A"*32 + b"> <" + b"B"*32 + b">"
        pdf = (b"data\n1 0 obj\n<< /Type /XRef /Size 2 /ID [ " + ids +
               b" ] >>\nstream\n" + ids + b"\nendstream\nendobj\nstartxref\n5\n%%EOF\n")
        changed = pdf.replace(b"A"*32, b"C"*32, 1)
        self.assertEqual(study.byte_difference(pdf, pdf), "identical")
        self.assertEqual(study.byte_difference(pdf, changed), "xref-id-only")
        for bad in (changed.replace(b"data", b"else"), changed.replace(b"C", b"Z"),
                    changed.replace(b"A", b"D"), changed + b"\n"):
            self.assertEqual(study.byte_difference(pdf, bad), "other")

    def test_classic_identifier_requires_complete_xref_and_trailer(self):
        ids = b"<" + b"A"*32 + b"> <" + b"B"*32 + b">"
        pdf = (b"data\nxref\n0 1\n0000000000 65535 f \ntrailer\n"
               b"<< /Size 1 /Root 3 0 R /Info 4 0 R /ID [ "+ids+b" ] >>\nstartxref\n5\n%%EOF\n")
        changed = pdf.replace(b"B"*32, b"C"*32)
        self.assertEqual(study.byte_difference(pdf, changed), "xref-id-only")
        for old, new in ((b"0 1\n", b"0 2\n"), (b"65535", b"abcde"), (b"/Size 1", b"/Size 2"),
                         (b"5\n%%", b"4\n%%"), (b"/ID ", b"/XX ")):
            self.assertEqual(study.byte_difference(pdf.replace(old, new), changed.replace(old, new)), "other")
        for other in (changed.replace(b"data", b"new!"), changed.replace(b"C"*32, b"Z"*32),
                      changed.replace(b"4 0 R", b"7 0 R")):
            self.assertEqual(study.byte_difference(pdf, other), "other")

    def test_control_order_and_clean_reference_are_fixed(self):
        plan = [(label, study.bp.daily.bench_edits.identify(files)["revision"])
                for label, files in study.history("sundial")]
        self.assertEqual(study.bench.measurements.digest(plan),
                         "45300873b2a5dbba6e185c9b053a23d90957845b7022286533b1ef9519cae33c")
        for pos in range(6):
            self.assertEqual(set(study.rotate(i)[pos] for i in range(6)), set(study.MODES))
        neighbours = [(a, b) for i in range(6) for a, b in zip(study.rotate(i), study.rotate(i)[1:])]
        self.assertCountEqual(neighbours, [(a, b) for a in study.MODES for b in study.MODES if a != b])
        row = dict(ms=150, calls=[dict(ms=80), dict(ms=40)], guard_ms=5, publish_ms=10, inspect_ms=12,
                   observer_ms=60, join_ms=3, resume_ms=50)
        parts = study.phases(row)
        self.assertEqual((parts["first"], parts["extra"], parts["other"]), (80, 40, 3))
        self.assertEqual(sum(parts.values()), row["ms"])
