# SPDX-License-Identifier: GPL-2.0-or-later
"""Original PDF pairs that vary one property while keeping the others fixed."""

from io import BytesIO
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Link
from pypdf.generic import (
    ArrayObject, BooleanObject, DecodedStreamObject, DictionaryObject, Fit, NameObject, NullObject,
    NumberObject, TextStringObject,
)

from tools import bench, bench_edits, compare_pdf


def specimen(*, code="0041", font="Helvetica", x=20, title="Gauge", nested=True, dest=1,
             top=68, direct=False, url="https://example.invalid/a", role="P",
             label="B", year=2025, renumber=False, identifier=False, remote=None):
    """A visible A, a named destination, outline, URI and tagged paragraph."""
    writer = PdfWriter()
    if renumber:
        writer._add_object(DictionaryObject())  # shift all following indirect references
    writer.add_metadata({"/CreationDate": f"D:{year}0101000000Z", "/ModDate": f"D:{year}0101000000Z"})
    for _ in range(2):
        writer.add_blank_page(120, 90)
    page = writer.pages[1]

    def stream(data):
        obj = DecodedStreamObject()
        obj.set_data(data)
        return writer._add_object(obj)

    # Change only the copyable text for the visible Latin A. The font still paints 0x41.
    cmap = stream(b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
                  b"/CMapName /Survey def /CMapType 2 def\n"
                  b"1 begincodespacerange <00> <ff> endcodespacerange\n"
                  b"1 beginbfchar <41> <" + code.encode() + b"> endbfchar\n"
                  b"endcmap CMapName currentdict /CMap defineresource pop end end")
    face = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/" + font), NameObject("/ToUnicode"): cmap,
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F"): writer._add_object(face)})})
    page[NameObject("/Contents")] = stream(
        f"/P <</MCID 0>> BDC BT /F 14 Tf {x} 30 Td (A) Tj ET EMC".encode())
    root = DictionaryObject({NameObject("/Type"): NameObject("/StructTreeRoot")})
    root_ref = writer._add_object(root)
    writer.root_object[NameObject("/StructTreeRoot")] = root_ref
    root[NameObject("/K")] = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/StructElem"), NameObject("/S"): NameObject("/" + role),
        NameObject("/Pg"): page.indirect_reference, NameObject("/P"): root_ref,
        NameObject("/K"): NumberObject(0),
    }))
    writer.set_page_label(1, 1, prefix=label)
    parent = writer.add_outline_item("Reach", 0)
    writer.add_outline_item(title, 1, parent=parent if nested else None, fit=Fit.xyz(20, 45, 1))
    fit = Fit.xyz(12, top, 1)
    link = writer.add_annotation(0, Link(rect=(5, 20, 35, 36), target_page_index=dest, fit=fit))
    if not direct:
        writer.add_named_destination("gauge", dest, fit)
        link[NameObject("/Dest")] = TextStringObject("gauge")
    second = writer.add_annotation(0, Link(rect=(42, 20, 72, 36), url=url))
    if remote:
        name, destination, window = remote
        second[NameObject("/A")] = DictionaryObject({
            NameObject("/S"): NameObject("/GoToR"),
            NameObject("/F"): writer._add_object(DictionaryObject({
                NameObject("/F"): TextStringObject(name)})),
            NameObject("/D"): (TextStringObject(destination) if isinstance(destination, str) else
                               ArrayObject([NumberObject(destination), NameObject("/XYZ"),
                                            NumberObject(0), NumberObject(top), NullObject()])),
            NameObject("/NewWindow"): BooleanObject(window),
        })
    if identifier:
        writer.generate_file_identifiers()
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


POPPLER = all(shutil.which(name) for name in ("pdfinfo", "pdftotext", "pdftoppm"))


def document_items(path, field, pages, suffix):
    """Document order can disagree with page order. None means no page association."""
    writer = PdfWriter()
    for _ in range(2):
        writer.add_blank_page(120, 90)
    if field == "bookmarks":
        for page in pages:
            writer.add_outline_item(f"{page}-{suffix}", page)
    else:
        children = ArrayObject()
        tree = DictionaryObject({NameObject("/Type"): NameObject("/StructTreeRoot"),
                                 NameObject("/K"): children})
        root = writer._add_object(tree)
        writer.root_object[NameObject("/StructTreeRoot")] = root
        for page in pages:
            node = DictionaryObject({
                NameObject("/Type"): NameObject("/StructElem"), NameObject("/S"): NameObject("/P"),
                NameObject("/P"): root, NameObject("/Alt"): TextStringObject(f"{page}-{suffix}")})
            if page is not None:
                node[NameObject("/Pg")] = writer.pages[page].indirect_reference
            children.append(writer._add_object(node))
    writer.write(path)


@unittest.skipUnless(POPPLER, "need Poppler")
class Semantics(unittest.TestCase):
    def test_remote_link_never_resolves_in_current_document(self):
        def link(name="outside.pdf", dest=42, new=False, **kwargs):
            pdf = PdfReader(BytesIO(specimen(remote=(name, dest, new), **kwargs)))
            return bench.pdf_semantics.links(pdf, pdf.pages[0], pdf.named_destinations)[1]["target"]
        a = link()
        self.assertEqual(a["destination"], {"page": 43, "mode": "/XYZ", "args": [0, 68, None]})
        self.assertEqual(link(dest="gauge")["destination"], {"name": "gauge"})
        self.assertEqual(a, link(renumber=True))
        for changed in (link("different.pdf"), link(dest=0), link(new=True), link(top=55)):
            self.assertNotEqual(a, changed)
        with self.assertRaisesRegex(RuntimeError, "remote"):
            link(dest=-1)

    def test_image_map_link_flag(self):
        action = {"/S": "/URI", "/URI": "https://example.invalid/"}
        original = bench.pdf_semantics.target(None, {"/A": action}, {})
        action["/IsMap"] = BooleanObject(True)
        self.assertNotEqual(original, bench.pdf_semantics.target(None, {"/A": action}, {}))
        action["/IsMap"] = TextStringObject("yes")
        with self.assertRaisesRegex(RuntimeError, "flag"):
            bench.pdf_semantics.target(None, {"/A": action}, {})

    def test_document_items_use_earliest_physical_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a.pdf", Path(tmp) / "b.pdf"
            for field in ("bookmarks", "structure"):
                for order, expected in (([1, 0], 1), ([None, 1, 0], 1), ([None, None], None)):
                    with self.subTest(field=field, order=order):
                        document_items(a, field, order, "a")
                        document_items(b, field, order, "b")
                        report = compare_pdf.compare_files(a, b, 72)
                        self.assertEqual(report["failures"], [field])
                        first = report["first_difference"]
                        self.assertEqual(first["page"], expected)
                        key = "title" if field == "bookmarks" else "Alt"
                        self.assertEqual(first["reference"][key], "0-a" if expected else "None-a")
                        self.assertEqual(first["candidate"][key], "0-b" if expected else "None-b")

    def pair(self, **changes):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a.pdf", Path(tmp) / "b.pdf"
            a.write_bytes(specimen())
            b.write_bytes(specimen(**changes))
            return compare_pdf.compare_files(a, b, 72)

    def test_metadata_object_numbers_and_equivalent_destinations(self):
        original = PdfReader(BytesIO(specimen()))
        shifted = PdfReader(BytesIO(specimen(renumber=True)))
        self.assertNotEqual(original.pages[1].indirect_reference.idnum,
                            shifted.pages[1].indirect_reference.idnum)
        for change in (dict(year=2026), dict(renumber=True), dict(identifier=True), dict(direct=True)):
            with self.subTest(**change):
                report = self.pair(**change)
                self.assertNotEqual(report["reference_sha256"], report["candidate_sha256"])
                self.assertEqual(report["failures"], [])
                self.assertNotIn("first_difference", report)

    def test_identical_ink_different_unicode(self):
        report = self.pair(code="0391")
        self.assertIn("p2 mapping", report["failures"])
        self.assertIn("p2 text", report["failures"])
        self.assertNotIn("p2 pixels", report["failures"])
        self.assertNotIn("p2 positions", report["failures"])
        self.assertNotIn("p2 geometry", report["failures"])
        first = report["first_difference"]
        self.assertEqual(first["page"], 2)
        self.assertEqual(first["reference"]["code"], "U+0041")
        self.assertEqual(first["candidate"]["code"], "U+0391")
        self.assertEqual(first["reference"]["gid"], first["candidate"]["gid"])
        self.assertEqual(first["reference"]["origin_pt"], [20, 60])

    def test_font_with_same_text(self):
        report = self.pair(font="Courier")
        self.assertIn("p2 fonts", report["failures"])
        self.assertNotIn("p2 text", report["failures"])
        self.assertEqual(report["first_difference"]["kind"], "font")

    def test_position_with_same_mapping(self):
        report = self.pair(x=23)
        self.assertIn("p2 positions", report["failures"])
        self.assertIn("p2 geometry", report["failures"])
        self.assertNotIn("p2 mapping", report["failures"])
        first = report["first_difference"]
        self.assertEqual(first["reference"]["origin_pt"], [20, 60])
        self.assertEqual(first["candidate"]["origin_pt"], [23, 60])

    def test_nonvisual_changes(self):
        for change, failure in (
            (dict(title="Marsh"), "bookmarks"), (dict(nested=False), "bookmarks"),
            (dict(dest=0), "p1 links"), (dict(top=50), "p1 links"),
            (dict(url="https://example.invalid/b"), "p1 links"),
            (dict(role="H1"), "structure"), (dict(label="C"), "p2 label"),
        ):
            with self.subTest(**change):
                report = self.pair(**change)
                self.assertEqual(report["failures"], [failure])
                first = report["first_difference"]
                self.assertEqual(first["page"], 1 if failure == "p1 links" else 2)
                self.assertNotEqual(first["reference"], first["candidate"])
                if failure == "p1 links":
                    rect = [42, 20, 72, 36] if "url" in change else [5, 20, 35, 36]
                    self.assertEqual(first["reference"]["rect_pdf_pt"], rect)

    def test_benchmark_reports_invisible_link_change(self):
        def compile_pdf(engine, source, folder):
            (folder / "main.log").write_text("")
            (folder / "main.fls").write_text("INPUT ./main.tex")
            (folder / "main.tex").write_bytes(source)
            (folder / "main.pdf").write_bytes(specimen(dest=int(engine == "reference")))
            return {"aux": {}, "ms": 1, "passes": 1}

        with patch.object(bench, "compile_document", side_effect=compile_pdf):
            entry = bench.measure("core", {"reference": "reference", "candidate": "changed"}, 1, 0, 72)
        self.assertEqual(entry["failures"], ["run 1 candidate p1 links"])
        first = entry["results"]["candidate"]["samples"][0]["first_difference"]
        self.assertEqual(first["reference"]["target"]["page"], 2)
        self.assertEqual(first["candidate"]["target"]["page"], 1)


@unittest.skipUnless(POPPLER and shutil.which("lualatex"), "need LuaLaTeX and Poppler")
class TypesetPairs(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.engine = bench.executable("lualatex")

    def build(self, case, tag, old=b"", new=b""):
        folder = self.root / tag
        folder.mkdir()
        source = (bench.ROOT / "benchmarks" / "semantics" / f"{case}.tex").read_bytes()
        if old:
            self.assertIn(old, source)
            source = source.replace(old, new, 1)
        result = bench.compile_document(self.engine, source, folder)
        if case == "math":
            # Check the actual loaded font, not just the TeX command or subset name.
            files = bench_edits.tex_inputs(folder)["files"]
            fonts = [f["sha256"] for f in files if f["name"] == "XITSMath-Regular.otf"]
            self.assertEqual(len(fonts), 1)
            result["font"] = fonts[0]
        else:
            self.assertGreaterEqual(result["passes"], 2)
            self.assertNotIn("Rerun LaTeX", (folder / "main.log").read_text(errors="replace"))
        evidence = []
        result.update(bench.fingerprint(folder / "main.pdf", 96, evidence=evidence))
        return result, evidence

    def test_empty_hyperref_info_retry_preserves_original(self):
        source = br"""\documentclass{article}
\usepackage{hyperref}
\begin{document}
\section{River}
See the \hyperlink{gauge}{gauge}. \hypertarget{gauge}{Reading}.
\end{document}
"""
        bench.compile_document(self.engine, source, self.root)
        pdf = self.root / "main.pdf"
        original = pdf.read_bytes()
        run = bench.run

        def reject_empty_title(command, folder):
            if command[0] == "pdftotext":
                path = folder / command[-2]
                if path == pdf:
                    self.assertEqual(PdfReader(path).metadata["/Title"], "")
                    raise RuntimeError("pdftotext exited -11")
                self.assertTrue(path.read_bytes().startswith(original))
            return run(command, folder)

        with patch.object(bench, "run", side_effect=reject_empty_title):
            result = bench.fingerprint(pdf, 72)
        self.assertIn("bbox_retry", result)
        self.assertEqual(result["bookmarks"][0]["title"], "River")
        self.assertEqual(result["pages"][0]["links"][0]["target"]["page"], 1)
        self.assertEqual(pdf.read_bytes(), original)
        with patch.object(bench, "run", side_effect=RuntimeError("persistent failure")):
            with self.assertRaisesRegex(RuntimeError, "persistent failure"):
                bench.bbox_layout(pdf)

    def test_same_font_version_and_math_symbols(self):
        base, left = self.build("math", "base")
        same, right = self.build("math", "repeat")
        self.assertEqual(same["font"], base["font"])
        self.assertEqual(bench.compare(base, same, left, right, {}), [])
        for case, old, new, original, changed in (
            ("bold", br"\symbfup{\nabla}", br"\nabla", "𝛁", "∇"),
            ("partial", br"\symup{\partial}", br"\symit{\partial}", "∂", "𝜕"),
            ("boundary", br"\partial\Omega", br"\partial\Theta", "Ω", "Θ"),
            ("contour", br"\oint", br"\int", "∮", "∫"),
        ):
            with self.subTest(case=case):
                other, right = self.build("math", case, old, new)
                self.assertEqual(other["font"], base["font"])
                report = {}
                failures = bench.compare(base, other, left, right, report)
                self.assertIn("p2 pixels", failures)
                self.assertIn("p2 mapping", failures)
                first = report["first_difference"]
                self.assertEqual(first["page"], 2)
                self.assertEqual(first["reference"]["char"], original)
                self.assertEqual(first["candidate"]["char"], changed)
                self.assertIn("XITS", first["reference"]["font"])
                self.assertGreater(first["reference"]["bbox_pt"][0], 0)
                self.assertIn("xy_px", first["pixel"])

    def test_pagination_and_printed_page_number(self):
        base, left = self.build("table", "base")
        moved, right = self.build("table", "moved", b"Marsh & 9\\\\\n\\pagebreak",
                                  b"\\pagebreak\nMarsh & 9\\\\")
        self.assertEqual(len(base["pages"]), len(moved["pages"]))
        self.assertIn("Marsh", [w[0] for w in left[0]["words"]])
        self.assertIn("Marsh", [w[0] for w in right[1]["words"]])
        report = {}
        failures = bench.compare(base, moved, left, right, report)
        self.assertIn("p1 pixels", failures)
        self.assertIn("p2 positions", failures)
        self.assertEqual(report["first_difference"]["page"], 1)
        self.assertEqual(report["first_difference"]["reference"]["char"], "M")

        wrong, right = self.build("table", "footer", br"\end{document}",
                                  br"\setcounter{page}{8}\end{document}")
        report = {}
        self.assertIn("p2 text", bench.compare(base, wrong, left, right, report))
        first = report["first_difference"]
        self.assertEqual(first["page"], 2)
        self.assertEqual(first["reference"]["char"], "2")
        self.assertEqual(first["candidate"]["char"], "8")
        self.assertGreater(first["reference"]["origin_pt"][1], 600)
