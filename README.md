# NovaTeX

**An experimental LuaHBTeX engine project for faster, compatible, complete PDFs.**

[中文立项书](docs/charter.zh-CN.md) · [开发计划](docs/roadmap.zh-CN.md) · [设计与验收](docs/design.zh-CN.md) · [Milestones](https://github.com/frangled123/novatex-engine/milestones)

NovaTeX aims to let authors keep their existing LuaLaTeX projects, fonts, packages and Lua code. Our first performance metric is time to a correct, complete PDF after a real edit. A quick paragraph preview, a cache hit on an identical file and a build with unresolved references have separate meanings.

**Status · research baseline.** The [native build recipe](docs/native-build.md) builds the pinned LuaHBTeX twice and tests the independent NovaTeX invocation against the pristine reference. Both builds have the same unmodified source. Engine optimization remains experimental. No end-to-end speedup is claimed.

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

NovaTeX 是一个独立的开源 TeX 引擎研发项目。我们从 LuaHBTeX 出发，逐项改造运行状态、字体初始化、宏展开和排版数据结构。默认模式以原版 LuaLaTeX 为参照，优先生成完整、可打印的 PDF。已有源码不需要添加项目专用标记。

第一阶段先解决两个可以复查的问题。一份文档的时间花在哪里？优化后，字形、文字语义、换行、分页或引用有没有改变？欢迎提交能够公开分发的最小复现样例。

## Project boundaries

- The initial reference is [TeX Live 2026.1 source](https://github.com/TeX-Live/texlive-source/tree/6a300188053b8f2ded89dbd52293732a706b9c0e/texk/web2c/luatexdir). The harness also works with other installed TeX Live releases. Keep results from different environments separate.
- The repository is independent of any downstream application. Benchmarks use original public fixtures. No private documents or font binaries are included.
- Read [Contributing](CONTRIBUTING.md) before sending a patch. The [development environment guide](docs/development.md) describes local and hosted checks.

## License

Original NovaTeX code, examples and documentation are licensed under the GNU General Public License, version 2 or any later version (`GPL-2.0-or-later`). See [LICENSE](LICENSE). External tools, fonts and packages retain their own licenses. NovaTeX is an independent project and is unaffiliated with the TeX Live, LuaTeX and LaTeX projects.
