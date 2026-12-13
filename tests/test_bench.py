# SPDX-License-Identifier: GPL-2.0-or-later
"""Deliberate regressions that must fail a compatibility comparison."""
import copy
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tools import bench, compare_pdf


def sample_pdf(text="A", ink=0, visible=True):
    # An independent, one-page test drawing. Hidden glyphs isolate text mapping.
    stream = f"BT /F 18 Tf {ink} g {0 if visible else 3} Tr 20 30 Td ({text}) Tj ET\n".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 120 90] /Contents 4 0 R "
        b"/Resources << /Font << /F 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(buf))
        buf.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(buf)
    buf.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets:
        buf.extend(f"{offset:010d} 00000 n \n".encode())
    buf.extend(f"trailer\n<< /Root 1 0 R /Size 6 >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(buf)


class Unit(unittest.TestCase):
    def test_reports_keep_raw_hash_separate(self):
        original = dict(aux={}, pages=[dict(text="A", size_pt=[1, 2], positions="x", pixels="rgb")])
        self.assertEqual(bench.differences(original, dict(original, pdf_sha256="other")), [])
        changed = copy.deepcopy(original)
        changed["pages"][0]["positions"] = "y"
        changed["pages"][0]["size_pt"] = [2, 1]
        changed["pages"].append({})
        changed["aux"][".toc"] = "changed"
        self.assertEqual(bench.differences(original, changed),
                         ["auxiliary output", "page count", "p1 size_pt", "p1 positions"])

    def test_small_samples(self):
        self.assertEqual(bench.summary([{"ms": 7}, {"ms": 3}]),
                         {"n": 2, "p50_ms": 5, "p95_ms": None})
        self.assertEqual(bench.summary([{"ms": n} for n in range(1, 21)])["p95_ms"], 19)

    def test_rerun_budget(self):
        def fake_run(cmd, folder, samples=None):
            (folder / "main.log").write_text("There were undefined references.")
            (folder / "main.pdf").write_bytes(sample_pdf())

        with tempfile.TemporaryDirectory() as td, patch.object(bench, "run", side_effect=fake_run) as proc:
            with self.assertRaisesRegex(RuntimeError, "converge"):
                bench.compile_document("fake", b"", Path(td))
            self.assertEqual(proc.call_count, bench.MAX_PASSES)

    def test_longtable_requests_multiple_passes(self):
        logs = iter(["Package longtable Warning: Table widths have changed. Rerun LaTeX."] * 2
                    + ["No further processing required."])

        def run(cmd, folder, samples=None):
            (folder / "main.log").write_text(next(logs))
            (folder / "main.pdf").write_bytes(sample_pdf())

        with tempfile.TemporaryDirectory() as tmp, patch.object(bench, "run", side_effect=run):
            self.assertEqual(bench.compile_document("fake", b"", Path(tmp))["passes"], 3)

    def test_stale_pdf(self):
        def fake_run(cmd, folder, samples=None):
            (folder / "main.log").write_text("OK")

        with tempfile.TemporaryDirectory() as td, patch.object(bench, "run", side_effect=fake_run):
            (Path(td) / "main.pdf").write_bytes(sample_pdf())
            with self.assertRaisesRegex(RuntimeError, "No PDF"):
                bench.compile_document("fake", b"", Path(td))

    def test_truncation(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "bad.pdf"
            path.write_bytes(sample_pdf()[:-8])
            with self.assertRaisesRegex(RuntimeError, "incomplete"):
                bench.fingerprint(path, 100)


@unittest.skipUnless(all(shutil.which(p) for p in ("pdftoppm", "pdftotext", "pdfinfo")), "need Poppler")
class RealPdf(unittest.TestCase):
    def compare(self, original, altered):
        with tempfile.TemporaryDirectory() as td:
            pdf = Path(td) / "sample.pdf"
            pdf.write_bytes(original)
            a = dict(bench.fingerprint(pdf, 100), aux={})
            pdf.write_bytes(altered)
            b = dict(bench.fingerprint(pdf, 100), aux={})
            return bench.differences(a, b)

    def test_ink_only(self):
        self.assertEqual(self.compare(sample_pdf(), sample_pdf(ink=0.5)), ["p1 pixels"])
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a.pdf", Path(tmp) / "b.pdf"
            a.write_bytes(sample_pdf())
            b.write_bytes(sample_pdf(ink=0.5))
            first = compare_pdf.compare_files(a, b, 100)["first_difference"]
            self.assertEqual((first["page"], first["kind"]), (1, "pixels"))
            self.assertEqual(first["reference"]["char"], "A")
            self.assertNotEqual(first["pixel"]["reference_rgb"], first["pixel"]["candidate_rgb"])
            self.assertTrue(all(v > 0 for v in first["pixel"]["xy_px"]))

    def test_text_only(self):
        diff = self.compare(sample_pdf("A", visible=False), sample_pdf("B", visible=False))
        self.assertIn("p1 text", diff)
        self.assertNotIn("p1 pixels", diff)


if __name__ == "__main__":
    unittest.main()
