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

`--case all` still selects the six cases above. `--case extended` runs the following three [workloads](workloads) or select one by name.

| Case | What to examine | Additional dependencies |
| --- | --- | --- |
| long | All 24 stations on distinct pages, forward reference, repeated mathematics | Standard LaTeX |
| bibliography | Two fictional entries, one BibTeX invocation after pass one, stable `.bbl` and resolved citations | BibTeX, kpsewhich and plain.bst |
| effects | A Lua append on every pass, exactly one line per pass across the build, plus a page reference | LuaLaTeX |

`--case semantics` compares the original [symbol and longtable documents](semantics/README.md) between engines. Their individual case names are `symbols` and `table`. The unittest suite covers deliberately altered versions.

## What is measured

Each fresh sample uses a new temporary directory and a new process per pass. Source staging precedes the timer. Elapsed time includes process launch, format and document processing, all required passes for these fixtures, auxiliary checks and writing the PDF. The bibliography case charges BibTeX to the first pass and records it separately in `processes`. Post-build fingerprinting, manifest hashing and verification of Lua events run outside the timer. System and font caches can be warm. The runner leaves them intact. This measures fresh project builds. Snapshots, resident sessions, aggregate process-tree RSS and browser startup remain outside the protocol.

The engine uses a fixed source epoch and UTC, disables shell escape and requests no Lua sockets. Only use reviewed engines and documents. These options alone do not sandbox arbitrary TeX or Lua. The case selector only accepts repository fixtures.

Runs alternate the order of the reference and candidate. Separate warmups are optional. Every build including warmups is compared with the first reference build. A fresh output file, valid PDF envelope, page count, page size, extracted words, bounding boxes, pixel fingerprint and selected auxiliary files are checked. The raw PDF digest is recorded for provenance. Logs with missing characters, font substitutions or overfull boxes fail these fixtures. The maximum is five passes. A non-converging document produces an error. Broader support for externally generated files is planned.

The default raster resolution is 120 dpi. Raise it for detailed visual investigations. Pixel agreement at one resolution does not imply full PDF equivalence. Both runners also check [PDF semantics](semantics/README.md) and retain the first differing page and available coordinates. Comparisons apply to the same rendering environment.

## Real edits

```sh
python3 tools/bench_edits.py --warmups 1 --runs 2 --output out/edits.json
```

This separate command uses the installed `lualatex` on both sides. The original [main.tex](edits/main.tex) reads [tide.tex](edits/tide.tex) with `\input`. Each trace starts in a new directory. A complete `seed` build resolves a forward reference and establishes the initial auxiliary files. The six steps then accumulate in order.

With [native twins](../docs/native-build.md), pass `--reference out/twins/bin/reference-lualatex --candidate out/twins/bin/candidate-lualatex` to either runner. The edit runner uses the candidate for the seed and retained tree and the reference for the clean tree. Omitting `--candidate` uses the selected reference throughout. An edit pair with different auxiliary states cannot isolate the cost of an engine change. Use fresh builds under equivalent conditions to compare the executables.

| Step | Change from the previous revision |
| --- | --- |
| `unchanged` | Leave both files untouched and run LuaLaTeX again |
| `first` | Change the morning count in the opening paragraph |
| `middle` | Give the midday paragraph a section on its own page, moving the evening survey from section 2 on page 2 to section 3 on page 3 |
| `last` | Update the count in the final paragraph |
| `preamble` | Change the place name defined before the document begins |
| `external` | Change only the gauge reading in `tide.tex` |

The `retained` tree keeps the previous auxiliary files. Each `clean` tree receives only the two frozen sources for that step. The pair order alternates across steps and reverses on successive traces within each phase. Both sides remove the old PDF and log before every pass. A change to existing auxiliary state triggers another pass even without a rerun warning. The same five-pass limit, timing boundaries and full-page comparisons apply to both trees. The check also reads the printed forward reference, the `sec:dusk` label and the destination heading on the actual final page. All three must match the expected section and page.

The JSON separates `warmups` and measured `runs`. Each trace records its seed separately from `steps`. Keep the unchanged control separate from the five edits. Each step records the previous and current revisions, changed files, execution order, two builds and failures. The revision is SHA-256 of a compact, key-sorted JSON object mapping both source names to their SHA-256 digests. Each build identifies its own staged inputs and records auxiliary digests before and after, `passes`, `passes_ms`, `first_pass_ms`, summed `rerun_ms`, total `ms`, page fingerprints and references.

On a difference, inspect `out/<failure_dir>/`. The `input` directory holds the edited sources and pre-build auxiliary files. The build directories contain the resulting files, excluding logs and recorder paths. Execution errors include attempted pass times. A failed retained build stops that trace. The tests deliberately restore a stale two-page PDF after a successful three-page build to exercise this path. These controls establish correctness on the installed engine and make no speedup claim.

## Reproducing a measurement

```sh
python3 tools/bench_edits.py --only last --warmups 1 --runs 30 --dpi 120 --output out/last-30.json
```

Each repetition builds the actual preceding source snapshot (`middle` here) from scratch and applies one change. The seed cost stays separate. This isolates the effect of the immediately preceding build. Omit `--only` to retain the entire history. For a second experiment use a new report name, check source and tool digests and compare one step at a time. Do not pool fresh builds, warmups, unchanged controls and edits. A new directory does not guarantee a cold OS or font cache.

Schema 3 stores `host`, `system`, `arch`, source epoch, DPI, engine, reader and CLI versions, executable and runner digests. Compare CPU model and cgroup limits where available. Host and account names, search paths and environment variables are excluded. Review executable version strings, basenames and diagnostic output before publication. Use only public fixtures.

Each successful build points to `manifests[manifest_sha256]` at the edit report root or within the fresh case. A manifest lists the final TeX pass's recognized, still readable files from `.fls` and embedded font paths from the log. The bibliography case adds the known database and resolved style. `recorder_order` and `log_fonts` are zero-based indices into `files`, including repeated observations. Compare order as well as the file list.

- `source_id` hashes a compact JSON array of scope, logical name and zero-based collision slot. Project names are relative, TeX tree names start at a known tree component and other files use the basename. The report exposes only the basename and digest. Collisions use local path sort order, independent of read order and contents. Moving the common root preserves the IDs. Adding or reordering indistinguishable external roots can reassign their slots. `sha256` measures content independently.
- The manifest is evidence for reproduction. It cannot certify safe cache reuse. Earlier passes, missing files, arbitrary Lua or external I/O, time, randomness and unusual font loading can escape it. The bibliography fixture covers a fixed plain BibTeX workflow only. Biber, arbitrary build graphs, shell escape and network effects remain unsupported.
- On Linux and macOS with `wait4` and `posix_spawn`, each timed process gets a small Python `-S` launcher to isolate it from the PDF reader's memory footprint. The launcher and wait overhead are timed. `peak_rss_kib` is the OS high-water mark for the waited child, normalized to KiB. Small processes may inherit a launcher-sized floor. The build reports the maximum across invocations. It excludes the parent harness and cannot describe simultaneous process-tree usage. Unsupported systems report `null` and an unavailable scope.
- For successful comparisons, `clean_minus_retained` by step or `reference_minus_candidate` by case summarizes the median of differences within measured pairs in milliseconds. At 30 or more pairs, `ci95_ms` gives a percentile bootstrap interval using 10,000 resamples with replacement, Python seed 1 and sorted ranks 250 and 9,750. Keep all measured pairs, including outliers. Shared-host drift, autocorrelation and systematic order effects can invalidate independence assumptions. This interval describes one experiment on one host. CI has no speed threshold.

## Interpreting reports

The PDF evidence introduced in schema 2 includes reader versions, page fonts, mapping and glyph geometry, links, labels, ordered bookmarks and structure roles. Word positions hash bounding boxes separately from text. On PDF differences, inspect `first_difference` in the affected sample of a fresh-project report or the affected step of an edit report. Full rasters and character traces stay out of JSON. An auxiliary-only difference has no PDF coordinates.

- Each sample records total milliseconds, per-pass values, count, auxiliary digests, PDF digest and per-page evidence. The report includes executable hashes, versions, platform, inputs and resolution. The fresh-project runner reports a median over all measured samples and omits P95 below 20 observations. The edit runner keeps raw pairs.
- Exit 0 means all requested controls passed. Exit 1 indicates a difference. Exit 2 indicates a setup, execution or validation failure. Investigate the earliest difference before making speed claims.
- A performance claim requires a distinct candidate, complete environment records, at least 30 paired observations and uncertainty estimates. Keep cold startup, changed-input builds, no-change reuse and preview-only latency separate. Public shared CI is a correctness signal.
- All fixtures are original and deliberately small. Extend the corpus with redistributable minimal examples. Do not submit private reports, full TeX installations or licensed fonts without permission.

## Inline Chinese math edits

`echo` and the independent `grid` worksheet exercise inline explanations, displayed arithmetic, nested files and forward references. In `grid` the first edit changes the width of a map in cells and metres. The second changes the number of interior cells and the resulting area, without changing the half-cell error bound. `tools/bench_prefix.py` alternates 30 distinct edits of each type per project. See the [installed CLI protocol](../docs/cli.zh-CN.md#导言结束处的引擎会话) for the five serial controls, invalidation and memory accounting.

The original GPL-2.0-or-later [ferry lecture](shuttle/main.tex) and [textile worksheet](loom/main.tex) contain nested inputs and computed readings. The ferry log grows through ordinary paragraph insertion and moves the page referenced by the first section. The independent textile worksheet exercises limited changes to measurements. Use the [lecture replay protocol](../docs/cli.zh-CN.md#真实改稿与依赖查找) for the locked short and sustained sessions, five serial controls, separate diagnostics and negative tests.

The original GPL-2.0-or-later [sundial worksheet](sundial/main.tex) estimates a flagpole's height from simultaneous shadow measurements. It uses a literal paragraph setting and a nested input whose name contains a space. Its nine revisions include a change to a reading in metres, a forward page reference moving from 3 to 4 and back, undo and restoration. See the [six-way replay](../docs/cli.zh-CN.md#段落设置与辅助文件) for the fresh-directory control, retained auxiliary files and independent delivery checks.
