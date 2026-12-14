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

Each sample in the six cases above uses a fresh temporary directory and a new process per pass. Source staging precedes the timer. Elapsed time includes process launch, format and document processing, all required passes for these fixtures, auxiliary checks and writing the PDF. Post-build fingerprinting runs outside the timer. System and font caches can be warm. The runner does not clear them. This measures fresh project builds. It does not yet measure snapshots, resident sessions, bibliography programs, process-tree RSS or browser startup.

The engine uses a fixed source epoch and UTC, disables shell escape and requests no Lua sockets. Only use reviewed engines and documents. These options alone do not sandbox arbitrary TeX or Lua. The case selector only accepts repository fixtures.

Runs alternate the order of the reference and candidate. Separate warmups are optional. Every build including warmups is compared with the first reference build. A fresh output file, valid PDF envelope, page count, page size, extracted words, bounding boxes, pixel fingerprint and selected auxiliary files are checked. The raw PDF digest is recorded for provenance. Logs with missing characters, font substitutions or overfull boxes fail these fixtures. The maximum is five passes. A non-converging document produces an error. Broader support for externally generated files is planned.

The default raster resolution is 120 dpi. Raise it for detailed visual investigations. Pixel agreement at one resolution does not imply full PDF equivalence. Both runners also check [PDF semantics](semantics/README.md) and retain the first differing page and available coordinates. Comparisons apply to the same rendering environment.

## Real edits

```sh
python3 tools/bench_edits.py --warmups 1 --runs 2 --output out/edits.json
```

This separate command uses the installed `lualatex` on both sides. The original [main.tex](edits/main.tex) reads [tide.tex](edits/tide.tex) with `\input`. Each trace starts in a new directory. A complete `seed` build resolves a forward reference and establishes the initial auxiliary files. The six steps then accumulate in order.

| Step | Change from the previous revision |
| --- | --- |
| `unchanged` | Leave both files untouched and run LuaLaTeX again |
| `first` | Change the morning count in the opening paragraph |
| `middle` | Give the midday paragraph a section on its own page, moving the evening survey from section 2 on page 2 to section 3 on page 3 |
| `last` | Update the count in the final paragraph |
| `preamble` | Change the place name defined before the document begins |
| `external` | Change only the gauge reading in `tide.tex` |

The `retained` tree keeps the previous auxiliary files. Each `clean` tree receives only the two frozen sources for that step. The pair order alternates across steps and reverses on successive traces within each phase. Both sides remove the old PDF and log before every pass. A change to existing auxiliary state triggers another pass even without a rerun warning. The same five-pass limit, timing boundaries and full-page comparisons apply to both trees. The check also reads the printed forward reference, the `sec:dusk` label and the destination heading on the actual final page. All three must match the expected section and page.

The JSON separates `warmups` and measured `runs`. Each trace records its seed separately from `steps`. Keep the unchanged control separate from the five edits. Each step records the previous and current revisions, changed files, execution order, two builds and failures. The revision is SHA-256 of a compact, key-sorted JSON object mapping both source names to their SHA-256 digests. Each build identifies its own staged inputs and records auxiliary digests before and after, `passes`, `passes_ms`, `first_pass_ms`, summed `rerun_ms`, total `ms`, page fingerprints and references. The seed lists observable TeX inputs from the recorder and log by basename and digest. Lua I/O can escape the recorder.

On a difference, inspect `out/<failure_dir>/`. The `input` directory holds the edited sources and pre-build auxiliary files. The build directories contain the resulting files, excluding logs and recorder paths. Execution errors include attempted pass times. A failed retained build stops that trace. The tests deliberately restore a stale two-page PDF after a successful three-page build to exercise this path. These controls establish correctness on the installed engine and make no speedup claim.

## Interpreting reports

Schema 2 adds PDF reader versions, page font, mapping and glyph geometry evidence, links, labels, ordered bookmarks and structure roles. Word positions now hash bounding boxes separately from text. On PDF differences, inspect `first_difference` in the affected sample of a fresh-project report or the affected step of an edit report. Full rasters and character traces stay out of JSON. An auxiliary-only difference has no PDF coordinates.

- Each sample records total milliseconds, per-pass values, count, auxiliary digests, PDF digest and per-page evidence. The report includes executable hashes, versions, platform, inputs and resolution. The fresh-project runner reports a median over all measured samples and omits P95 below 20 observations. The edit runner keeps raw pairs.
- Exit 0 means all requested controls passed. Exit 1 indicates a difference. Exit 2 indicates a setup, execution or validation failure. Investigate the earliest difference before making speed claims.
- A performance claim requires a distinct candidate, complete environment records, at least 30 paired observations and uncertainty estimates. Keep cold startup, changed-input builds, no-change reuse and preview-only latency separate. Public shared CI is a correctness signal.
- All fixtures are original and deliberately small. Extend the corpus with redistributable minimal examples. Do not submit private reports, full TeX installations or licensed fonts without permission.
