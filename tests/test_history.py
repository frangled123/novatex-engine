# SPDX-License-Identifier: GPL-2.0-or-later
"""Negative controls independent of Linux fork and the native engine build."""

from pathlib import Path
import tempfile
import unittest

from tools import check_history as history


class History(unittest.TestCase):
    @staticmethod
    def document(page=22):
        lines = [f"Morning watch 3.1 Return sheet . . . {page}",
                 f"Morning watch Copper Reach return sheet is section 3.1 on page {page}. "
                 "north pier Pencil marks"]
        lines.extend(f"Copper Reach Transect code {n} Depth" for n in range(1, 19))
        lines.append("Evening watch Copper Reach")
        if page == 23:
            lines.append("A delayed sounding")
        lines.append("Return sheet Copper Reach received seven charts")
        aux = br"\newlabel{terminal}{{3.1}{" + str(page).encode() + b"}}"
        toc = br"\numberline {3.1}Return sheet}{" + str(page).encode() + b"}"
        return [{"words": line.split()} for line in lines], aux, toc

    def test_old_pdf_with_unchanged_or_new_aux_is_never_accepted(self):
        pages, aux, toc = self.document()
        for case in ("seed", "undo"):
            self.assertEqual(history.check_content(pages, aux, toc, history.revision(case)), 22)
        for case in (*history.PREFIX, *history.TAIL):
            with self.subTest(case=case), self.assertRaises(RuntimeError):
                history.check_content(pages, aux, toc, history.revision(case))
        changed, new_aux, new_toc = self.document(23)
        sources = history.revision("repaginate")
        self.assertEqual(history.check_content(changed, new_aux, new_toc, sources), 23)
        for index in (0, 1):
            mixed = changed.copy()
            mixed[index] = pages[index]
            with self.subTest(page=index + 1), self.assertRaisesRegex(RuntimeError, "printed|forward"):
                history.check_content(mixed, new_aux, new_toc, sources)
        for bad_aux, bad_toc in [(aux, new_toc), (new_aux, toc), (new_aux * 2, new_toc)]:
            with self.assertRaisesRegex(RuntimeError, "label|contents"):
                history.check_content(changed, bad_aux, bad_toc, sources)

    def test_boundary_requires_executed_reads_shipped_pages_and_exact_offset(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            pdf, fls = folder / "main.pdf", folder / "main.fls"
            pdf.write_bytes(b"%PDF-1.7")
            reads = "INPUT ./main.tex\nINPUT ./main.aux\nINPUT ./main.toc\n"
            fls.write_text(reads)
            stats = dict(prefix_pages=20, open_files=6, prefix_pdf_bytes=8)
            history.prefix_evidence(folder, stats)
            self.assertEqual(stats["local_reads"], ["main.tex", "main.aux", "main.toc"])
            for key in ("prefix_pages", "open_files", "prefix_pdf_bytes"):
                with self.assertRaisesRegex(RuntimeError, "boundary"):
                    history.prefix_evidence(folder, {**stats, key: stats[key] + 1})
            for log in (reads + "INPUT ./body.tex\n", reads.split("INPUT ./main.toc")[0],
                        reads.replace("main.aux", "main.toc")):
                fls.write_text(log)
                with self.assertRaisesRegex(RuntimeError, "boundary"):
                    history.prefix_evidence(folder, stats)
            fls.write_text(reads)
            pdf.write_bytes(b"%PDF-1.7\n%%EOF")
            with self.assertRaisesRegex(RuntimeError, "boundary"):
                history.prefix_evidence(folder, {**stats, "prefix_pdf_bytes": pdf.stat().st_size})
