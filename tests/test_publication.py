# SPDX-License-Identifier: GPL-2.0-or-later
"""Negative controls for replacement after an independent PDF comparison."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import bench, bench_edits, bench_session, publication


class PublicationTest(unittest.TestCase):
    def setUp(self):
        out = bench.ROOT / "out"
        out.mkdir(exist_ok=True)
        work = tempfile.TemporaryDirectory(dir=out)
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name) / "candidate"
        self.sink = publication.Publication(Path(work.name) / "result")
        self.sources = bench_session.original()
        bench_session.stage(self.folder, self.sources)
        self.payload = b"already inspected data"
        (self.folder / "main.pdf").write_bytes(self.payload)
        (self.folder / "main.log").write_text("")
        (self.folder / "main.fls").write_text("INPUT ./main.tex\nINPUT ./body.tex\n")
        self.sink.pdf.write_bytes(b"previous result")
        self.ticket = self.sink.begin(self.sources)
        row = dict(pdf_sha256=bench.sha(self.payload), aux={}, pages=[{"text": "a"}],
                   status="verified", manifest_sha256=bench.measurements.register_inputs(self.folder, {}))
        self.entry = dict(bench_edits.identify(self.sources), differences={},
                          builds=dict(clean=row, session=dict(row)))

    def rejected(self, message):
        with self.assertRaisesRegex(publication.Refused, message):
            self.sink.commit(self.ticket, self.entry, self.folder)
        self.assertEqual(self.sink.pdf.read_bytes(), b"previous result")
        self.assertEqual(list(self.sink.pdf.parent.iterdir()), [self.sink.pdf])

    def test_ready_can_publish_only_once(self):
        self.sink.commit(self.ticket, self.entry, self.folder)
        self.assertEqual(self.sink.pdf.read_bytes(), self.payload)
        with self.assertRaisesRegex(publication.Refused, "superseded"):
            self.sink.commit(self.ticket, self.entry, self.folder)

    def test_reject_late_ticket_even_when_source_is_back_to_a(self):
        self.sink.begin(bench_session.edit(self.sources, "last"))
        again = self.sink.begin(self.sources)
        self.assertEqual(self.ticket.revision, again.revision)
        self.sink.cancel(self.ticket)
        self.rejected("superseded")
        self.sink.commit(again, self.entry, self.folder)

    def test_toc_requires_both_verified_hashes_and_unchanged_bytes(self):
        toc = self.folder / "main.toc"
        toc.write_bytes(b"page 22")
        self.rejected("inputs-changed")
        self.entry["builds"]["session"]["aux"] = bench.auxiliary_state(self.folder)
        self.rejected("unverified")
        self.entry["builds"]["clean"]["aux"] = bench.auxiliary_state(self.folder)
        toc.write_bytes(b"page 23")
        self.rejected("inputs-changed")
        toc.write_bytes(b"page 22")
        self.sink.commit(self.ticket, self.entry, self.folder)
        self.assertEqual(self.sink.pdf.read_bytes(), self.payload)

    def test_cancel_during_write_keeps_last_success(self):
        with patch("tools.publication.os.fsync", side_effect=lambda _: self.sink.cancel(self.ticket)):
            self.rejected("superseded")

    def test_lua_receipt_requires_both_runs_and_unchanged_bytes(self):
        receipt = self.folder / "main.events"
        receipt.write_bytes(b"wrong")
        self.entry["builds"]["session"]["events"] = "expected"
        self.rejected("events-changed")
        self.entry["builds"]["clean"]["events"] = "expected"
        self.rejected("events-changed")
        receipt.write_bytes(b"expected")
        self.sink.commit(self.ticket, self.entry, self.folder)
        self.assertEqual(self.sink.pdf.read_bytes(), self.payload)

    def test_cross_project_ticket_never_transfers(self):
        self.ticket = publication.Publication(self.folder.parent / "other").begin(self.sources)
        self.rejected("superseded")

    def test_refuse_modified_pdf_source_aux_or_environment(self):
        (self.folder / "main.pdf").write_bytes(b"changed")
        self.rejected("pdf-changed")
        (self.folder / "main.pdf").write_bytes(self.payload)
        (self.folder / "main.tex").write_bytes(b"other")
        self.rejected("inputs-changed")
        bench_session.stage(self.folder, self.sources)
        (self.folder / "main.aux").write_bytes(b"new label")
        self.rejected("inputs-changed")
        with patch.dict(bench.ENV, SOURCE_DATE_EPOCH="0"):
            self.rejected("environment-changed")

    def test_silent_mismatch_and_failed_attempt_never_publish(self):
        original = self.entry["builds"]["session"]
        for change in ({"status": "failed"}, {"manifest_sha256": "other"},
                       {"pages": [{"text": "b"}]}, {"aux": {".aux": "new"}}):
            with self.subTest(change=change):
                self.entry["builds"]["session"] = dict(original, **change)
                self.rejected("unverified")
        self.entry["builds"]["session"] = original
        del self.entry["differences"]
        self.rejected("unverified")

    def test_recheck_missing_input_and_recorder_order_at_commit(self):
        (self.folder / "main.fls").write_text("INPUT ./body.tex\nINPUT ./main.tex\n")
        self.rejected("inputs-changed")
        (self.folder / "main.fls").write_text("INPUT ./main.tex\nINPUT ./body.tex\n")
        (self.folder / "local-note.tex").write_text("appeared")
        self.rejected("inputs-changed")

    def test_replace_failure_keeps_previous_and_cleans_temporary_file(self):
        with patch("tools.publication.os.replace", side_effect=OSError("full")):
            with self.assertRaises(OSError):
                self.sink.commit(self.ticket, self.entry, self.folder)
        self.assertEqual(self.sink.pdf.read_bytes(), b"previous result")
        self.assertEqual(list(self.sink.pdf.parent.iterdir()), [self.sink.pdf])
