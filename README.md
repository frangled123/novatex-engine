# NovaTeX

**Independent engine development has ended. 独立引擎研发已结束。**

This repository preserves the experiments, comparison data and original test cases. No stable release is planned. Use a supported LuaLaTeX installation for production.

[Final study (中文)](docs/decision32.zh-CN.md) · [Replay the measurements](benchmarks/general/round32/README.md) · [Three reproducible cases](reproductions/README.md) · [中文复现指南](reproductions/README.zh-CN.md)

[中文立项书](docs/charter.zh-CN.md) · [历史路线图](docs/roadmap.zh-CN.md) · [设计与验收](docs/design.zh-CN.md) · [Milestones](https://github.com/frangled123/novatex-engine/milestones)

## Final decision

NovaTeX investigated how quickly an author could get a correct, complete PDF after editing an existing LuaLaTeX project. The final Linux study covered 106 qualifying projects and 462 revisions. The eight-project timing panel did not establish a consistent advantage for the new execution loop. Summed over both run orders, the loop took 301.67 seconds against 290.47 seconds with the same binary's V3 switch off. Only two new external projects reached the timing panel. The results are specific to these workloads.

[PR #113](https://github.com/frangled123/novatex-engine/pull/113) records the comparison. The four V3 experiments remain outside `main`. Their original commits are available for replication.

| Stage | Preserved revision |
| --- | --- |
| [31A · Token storage](https://github.com/frangled123/novatex-engine/pull/109) | [`54ba52013a`](https://github.com/frangled123/novatex-engine/tree/54ba52013aa2b3b9bc098b620de7d85a4ef98e7a) |
| [31B · Macro predecoding](https://github.com/frangled123/novatex-engine/pull/110) | [`6292277d77`](https://github.com/frangled123/novatex-engine/tree/6292277d77a55d9c3e4d44d98efa46696ae2f084) |
| [31C · Execution loop](https://github.com/frangled123/novatex-engine/pull/111) | [`21ab39fcc2`](https://github.com/frangled123/novatex-engine/tree/21ab39fcc27fabd965019e2d74f2f3d6bae8ce4b) |
| [31D · Validation and timing](https://github.com/frangled123/novatex-engine/pull/112) | [`ab2b7c9d25`](https://github.com/frangled123/novatex-engine/tree/ab2b7c9d25c654c2d2ad1e63b71dad4096664975) |

## Research baseline

The [native build recipe](docs/native-build.md) builds the pinned LuaHBTeX twice and tests the independent NovaTeX invocation against the pristine reference. Both builds have the same unmodified source. The optimizations remain experimental. The study above reports results for specific test configurations.

An optional [phase profiler](docs/profiling.md) builds a third executable to measure per-pass engine costs. Timing is disabled by default. The unpatched pair remains available for control runs.

The [release review](docs/release.zh-CN.md) records reproducibility checks, local measurements, known differences and rollback steps. The [third-party inventory](docs/third-party.zh-CN.md) lists outstanding redistribution questions. No stable release has been approved.

The [verified development preview](docs/delivery29.zh-CN.md) can build a trusted project with `python3 tools/develop.py benchmarks/edits/main.tex --output out/verified --full`. Create the `out` parent first. Only the explicitly selected Linux research profile can restore a live checkpoint. The command reports each fallback and leaves the system installation alone.

## Try the baseline

Use Python 3.10+, LuaLaTeX from TeX Live and Poppler (`pdfinfo`, `pdftotext`, `pdftoppm`). Install the [PDF reader dependencies](docs/development.md#start-here) in a virtual environment. Run from the checkout root.

```sh
python3 -m unittest discover -s tests -v
python3 tools/bench.py --case core --runs 3
python3 tools/bench.py --case refs --candidate lualatex --runs 1
```

The last command is a self-comparison. It verifies the measurement pipeline. The [benchmark protocol](benchmarks/README.md) covers the full set of cases, limitations and the distinction between cold and repeat builds. For an independent executable, first follow the [native build and verification steps](docs/native-build.md).

To [replay five edits and an unchanged control](benchmarks/README.md#real-edits) with the installed LuaLaTeX, run `python3 tools/bench_edits.py --output out/edits.json`. Each step checks the complete PDF against a clean build of the same revision.

Both benchmarks check symbols, fonts, bookmarks, links and document structure. To inspect two existing, trusted PDFs, run `python3 tools/compare_pdf.py reference.pdf candidate.pdf`. See the [minimal reproductions and coordinate conventions](benchmarks/semantics/README.md).

Run `python3 tools/bench.py --case extended --candidate lualatex` for the 24-page document, BibTeX and Lua file writes. The [measurement guide](benchmarks/README.md#reproducing-a-measurement) covers dependency fingerprints, RSS and 30-pair runs.

## 中文简介

NovaTeX 以原版 LuaLaTeX 为参照，研究修改文档后获得正确、完整 PDF 所需的时间。第 32 轮结束后，项目停止独立引擎研发，保留源码、测试和原始记录供复核。第 31 轮的四个实验分支未合入主线。

[最终评估](docs/decision32.zh-CN.md)说明性能收益及其适用范围。[三个原创案例](reproductions/README.zh-CN.md)分别检验外部文件变化、Lua 写入次数和提前预览的完整性。历史路线图只供查阅。

## Project boundaries

- The initial reference is [TeX Live 2026.1 source](https://github.com/TeX-Live/texlive-source/tree/6a300188053b8f2ded89dbd52293732a706b9c0e/texk/web2c/luatexdir). The harness also works with other installed TeX Live releases. Keep results from different environments separate.
- The repository is independent of any downstream application. Benchmarks use original public fixtures. No private documents or font binaries are included.
- [Contributing](CONTRIBUTING.md) records the original review process. The [development environment guide](docs/development.md) describes local and hosted checks.

## License

Original NovaTeX code, examples and documentation are licensed under the GNU General Public License, version 2 or any later version (`GPL-2.0-or-later`). See [LICENSE](LICENSE). External tools, fonts and packages retain their own licenses. NovaTeX is an independent project and is unaffiliated with the TeX Live, LuaTeX and LaTeX projects.
