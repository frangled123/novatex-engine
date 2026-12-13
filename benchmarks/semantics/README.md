# PDF semantic comparisons

The [fresh-project](../../tools/bench.py) and [edit](../../tools/bench_edits.py) runners use the same PDF comparison after timing the build. Follow the [environment instructions](../../docs/development.md#start-here) first. Use trusted PDFs only. The checks parse the files locally and never follow document links.

## Reproduce one changed symbol

Run once from the repository root with a new `out/symbol` directory. Both builds load the installed XITS Math Regular file. The source has a common first page so the first difference must be on page 2.

```sh
python3 - <<'PY'
from pathlib import Path
from tools import bench

source = Path("benchmarks/semantics/math.tex").read_bytes()
plain = source.replace(br"\symbfup{\nabla}", br"\nabla", 1)
for name, body in (("bold", source), ("plain", plain)):
    folder = Path("out/symbol", name)
    folder.mkdir(parents=True)
    bench.compile_document(bench.executable("lualatex"), body, folder)
PY
python3 tools/compare_pdf.py out/symbol/bold/main.pdf out/symbol/plain/main.pdf --dpi 96
```

Expect exit code 1, a page 2 difference between **𝛁** (`U+1D6C1`) and **∇** (`U+2207`), and the glyph origins and boxes. Compare either file with itself for exit code 0. Exit code 2 indicates an execution or validation error. This standalone command checks only the PDFs. The two build runners additionally compare auxiliary outputs.

## Read the evidence

- Fresh-project JSON stores `first_difference` on a differing sample under `results`. The edit runner stores it on a differing step. The standalone command prints it at the top level. The smaller `failures` list still reports every affected page and category.
- Pages are one-based. For fresh projects, `reference` means the first reference build and `candidate` means the sample under test. For edit pairs these fields mean the clean and retained builds respectively.
- The diagnostic selects the earliest affected page. Within a page, it compares glyphs in PDF drawing order, then font resources, link rectangles, labels and Poppler words. `origin_pt` and `bbox_pt` are in points from the upper left of an unrotated page. A glyph record includes the Unicode character, code point, font, size and local glyph ID. A changed raster also gives the first RGB difference in scan order as `pixel.xy_px` from the upper left, starting at zero. For an ink-only change, a glyph intersecting that pixel provides context. Graphics can have no corresponding glyph.
- Internal links and bookmarks resolve named and direct destinations to physical pages, view modes and operands. `rect_pdf_pt` and destination `args` use native PDF user space, normally points from the lower left. For `/XYZ`, operands are left, top and zoom. URI targets are compared literally. Some items, such as page labels and structure roles, have no geometric location. The reader reports the available page association without fabricating coordinates.
- The comparator ignores creation/modification times, trailer IDs, indirect object numbers and six-letter font subset prefixes. It compares font names, style flags, matched resource formats and encodings, per-character Unicode and geometry. Subset-local glyph IDs and whole-file digests are evidence only.

Document order can differ from page order. The reader considers every changed bookmark and structure item, including either endpoint of a changed destination. Items without a page take precedence only if there is no page-local evidence. Ties retain comparison order.

If Poppler fails to emit or parse the bounding-box XHTML for a PDF with empty document information (for example, a default `hyperref` title), the harness retries the same command once. It appends an incremental update to a temporary copy to clear only empty Info strings. It records `bbox_retry` and still uses the original for rendering, hashing and both semantic readers. A second failure fails validation. The Linux control simulates the initial extraction error. The reported macOS Poppler 26.04 failure needs a native retest.

## Controls and limits

Run `python3 -m unittest discover -s tests -p 'test_pdf_semantics.py' -v`. All fixture content is original. Tests generate temporary PDFs and require no manuscript or external service.

| Source | Control |
| --- | --- |
| [math.tex](math.tex) | Repeated rendering and four single edits to bold nabla, partial derivative, boundary and contour integral. The test verifies identical SHA-256 of the loaded XITS font for all pairs. |
| [table.tex](table.tex) | Move one row across a page boundary with the same total page count. Separately change only the last printed page number. |
| [Generated pairs](../../tests/test_pdf_semantics.py) | Change a used ToUnicode entry from Latin A to Greek Alpha with the same ink, move a glyph, switch fonts, alter a bookmark title or hierarchy, change a URI, an internal destination page or coordinate, a page label or a tag role. Positive controls vary dates, trailer IDs, object numbers and named versus direct destinations. |

These checks cover used characters, common actions and ordered structure roles with page associations, alternate text and replacement text. They do not compare complete font programs, unused CMap entries, all marked-content bindings, accessibility conformance, active content or SyncTeX. Unsupported link actions fail validation. The fixtures use unrotated pages. Compare within a fixed renderer and font environment.
