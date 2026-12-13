# Complete PDF comparison protocol

Run from the repository root. Dependencies are described in [Development](../docs/development.md).

```sh
python3 tools/bench.py --case core --runs 3
python3 tools/bench.py --case all --candidate lualatex --output out/control.json
python3 tools/bench.py --case refs --candidate /path/to/candidate --warmups 1 --runs 5 --dpi 144
```

The candidate must support the lualatex command line and generate main.pdf, main.log and standard auxiliary output. Passing the installed lualatex as both executables is a self-check. For repeat runs, provide a fresh output name. The tool never overwrites a report.

| Case | What to examine | Additional dependencies |
| --- | --- | --- |
| core | Active characters, local scope, expansion, repeated paragraphs and inline/display mathematics | amsmath |
| refs | Contents, forward references, page numbering and multiple passes | Standard LaTeX |
| math | Bold and ordinary Nabla, fractions, integral, matrices and delimiters | unicode-math, XITS Math |
| cjk | Chinese punctuation, two columns, headings and mixed mathematics | ctex, Fandol, LuaTeX-ja, unicode-math |
| lua | Real Lua callbacks, node identity and direct access | LuaLaTeX |
| drawing | Paths, labels, dash patterns and node placement | TikZ |

## What is measured

Each sample uses a fresh temporary directory and a new process per pass. Source staging precedes the timer. Elapsed time includes process launch, format and document processing, all required passes for these fixtures, auxiliary checks and writing the PDF. Post-build fingerprinting runs outside the timer. System and font caches can be warm. The runner does not clear them. This measures fresh project builds. It does not yet measure snapshots, resident sessions, incremental edits, bibliography programs, process-tree RSS or browser startup.

The engine uses a fixed source epoch and UTC, disables shell escape and requests no Lua sockets. Only use reviewed engines and documents. These options alone do not sandbox arbitrary TeX or Lua. The case selector only accepts repository fixtures.

Runs alternate the order of the reference and candidate. Separate warmups are optional. Every build including warmups is compared with the first reference build. A fresh output file, valid PDF envelope, page count, page size, extracted words, bounding boxes, pixel fingerprint and selected auxiliary files are checked. The raw PDF digest is recorded for provenance. Logs with missing characters, font substitutions or overfull boxes fail these fixtures. The maximum is five passes. A non-converging document produces an error. Broader support for externally generated files is planned.

The default raster resolution is 120 dpi. Raise it for detailed visual investigations. Pixel agreement at one resolution does not imply full PDF equivalence. The harness does not yet inspect individual glyph IDs, tagging, links or SyncTeX. Comparisons apply to the same rendering environment.

## Interpreting reports

- Each sample records total milliseconds, per-pass values, count, auxiliary digests, PDF digest and per-page evidence. The report includes executable hashes, versions, platform, inputs and resolution. The median uses all measured samples. P95 is omitted below 20 observations.
- Exit 0 means all requested controls passed. Exit 1 indicates a difference. Exit 2 indicates a setup, execution or validation failure. Investigate the earliest difference before making speed claims.
- A performance claim requires a distinct candidate, complete environment records, at least 30 paired observations and uncertainty estimates. Keep cold startup, changed-input builds, no-change reuse and preview-only latency separate. Public shared CI is a correctness signal.
- All fixtures are original and deliberately small. Extend the corpus with redistributable minimal examples. Do not submit private reports, full TeX installations or licensed fonts without permission.
