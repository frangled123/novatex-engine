# Native LuaHBTeX baseline

[Issue 4](https://github.com/frangled123/novatex-engine/issues/4) checks whether an independently named executable can run an existing LuaLaTeX document without changing the result. The candidate and reference both use the unmodified [pinned source](../upstream.json), including upstream's Lua, Kpathsea, Graphite and HarfBuzz. No engine patch or acceleration is enabled.

## Rebuild on Linux

Use a disposable checkout with a path free of spaces. Start in the repository root and activate the [TeX and Python environment](development.md). Use the same shell configuration for building and testing. The tested route needs GCC, G++, GNU Make, git, gzip, tar, standard Unix build tools and curl for the public archive. On Ubuntu install `build-essential`, `git`, `curl` and `pkg-config` alongside the documented TeX dependencies. Do the build as a regular user.

```sh
mkdir -p out
commit=$(python3 -c 'import json; print(json.load(open("upstream.json"))["commit"])')
curl -fsSL --proto '=https' --retry 3 -o out/texlive-source.tar.gz \
  "https://codeload.github.com/TeX-Live/texlive-source/tar.gz/$commit"
python3 tools/build_twins.py --archive out/texlive-source.tar.gz --jobs 4
python3 tools/check_twins.py
```

The archive is about 143 MiB. Once downloaded, reuse it offline. Before extraction the builder checks the exact archive SHA-256 and the embedded Git commit. It also checks the source and binary versions. Stop and investigate a mismatch, including an upstream repack. Never bypass the digest check to use a newer tree. The pinned archive is from the TeX Live 2026.1 source release. The executable banner says TeX Live 2026.

For another build choose a new directory with `--output out/second`, then run `python3 tools/check_twins.py --build out/second --output out/second-checks`. Both commands refuse to reuse an output directory. Keep the default system installation intact. The scripts do not run `make install`, edit the distribution, install fonts, rewrite the system format or modify the interactive PATH.

## What to verify

The builder uses upstream's configure and recursive make rules with two independent object trees. Both use `CFLAGS=-O0` and `CXXFLAGS=-O0`. It finishes the required libraries in dependency order before starting the parallel engine target. Building the web2c target directly in parallel from an empty tree can start the Lua HarfBuzz bindings before `hb.h` exists. The two executables can have identical bytes. They must come from their own build directories and occupy different files.

| Local path under `out/twins/` | Evidence |
| --- | --- |
| `build.json` | Upstream commit, empty patch list, commands, flags, tool versions, hashes of the builder, executables, launchers, TeX configuration and generated format |
| `reference/build.log`, `candidate/build.log` | Native compiler commands and messages for each independent configure and make |
| `bin/luahbtex`, `bin/novatex` | Separate, unmodified native programs, each verified against its own web2c build |
| `formats/lualatex.fmt`, `formats/init.log` | Shared format generated once by the fresh reference from the active distribution's `lualatex.ini` |
| `bin/reference-lualatex`, `bin/candidate-lualatex` | Local entry points selecting `--progname=lualatex --fmt=lualatex` and executing their own native binaries |

An executable outside the distribution changes Kpathsea's automatic root discovery. The launchers use the active `kpsewhich` to locate the configuration and distribution roots at build time, keep the format search in the isolated directory, and give both engines the same local home, variable tree and cache. Keep the original TeX activation for any extra macro and font trees. The launchers contain local paths. Regenerate them after moving the project or switching distributions. Keep launchers, logs, archives, binary files and font data out of commits.

The [lookup document](../benchmarks/workloads/lookup.tex) asks the running engine for the program name, class, Lua module, cache and font. The verifier checks the actual format, class, module and cached Latin Modern read in the recorder and the embedded font in the log. It checks a complete PDF after warming the cache and rejects wrong artifacts before and after the suite.

To reproduce the naming failure, run the candidate directly in an empty directory with format creation disabled. Expect exit 1, a diagnostic about missing `novatex.fmt` and no PDF. Then use the normal candidate launcher in the same directory. It must load `lualatex.fmt` and produce the document.

```sh
base="$PWD/out/twins"
mkdir out/unqualified
cp benchmarks/workloads/lookup.tex out/unqualified/main.tex
(
  cd out/unqualified || exit
  TEXMFCNF="$(kpsewhich -var-value=TEXMFCNF)" TEXFORMATS="$base/formats" \
    HOME="$base/home" PATH="$base/bin" MKTEXFMT=0 "$base/bin/novatex" \
    --no-mktex=fmt --no-shell-escape --nosocket -halt-on-error -interaction=nonstopmode main.tex
)
(
  cd out/unqualified || exit
  "$base/bin/candidate-lualatex" --no-shell-escape --nosocket -recorder -halt-on-error main.tex
)
```

The verifier runs the six original cases, three extended cases, both semantic fixtures and the two-file edit history. Each fresh case retains a warmup pair, including its PDF comparison. First-use font setup can load additional files, so the dependency comparison uses the subsequent measured pair. The candidate also builds the edit seed and retained tree. The reference builds every clean revision. Compare the reports in `out/twin-checks/` with [the benchmark protocol](../benchmarks/README.md). Only after all checks succeed does `verified.json` link the build, resolver evidence and four report hashes.

Generating a format twice with the same engine, epoch and recorded inputs has produced different format bytes and dump memory counts on Linux. The [release review](release.zh-CN.md) documents temporary tokens, garbage collection and free memory in the dump. Verify each loaded format by path and digest, then compare complete PDFs with independently generated formats.

## Scope and rollback

This is a compilation and compatibility check. First-use work, retained auxiliary state, the shared cache and disabled compiler optimizations make these runs unsuitable for acceleration claims. The installed macro and font trees can differ across hosts. Compare within one environment and retain the input digests. The test does not establish bitwise reproducibility across compilers or arbitrary Lua and Kpathsea behavior. The commands here target Linux. See the [platform matrix](qualification.zh-CN.md) for macOS, Windows and WebAssembly coverage and limits.

If a build or lookup fails, inspect its local log, fix the dependency and use a new output directory. Continue baseline testing with `python3 tools/bench.py --case all --candidate lualatex` and `python3 tools/bench_edits.py` without either generated launcher. The stock command needs no rollback step. The [upstream source](https://github.com/TeX-Live/texlive-source/tree/6a300188053b8f2ded89dbd52293732a706b9c0e) and bundled dependencies keep their own licenses. This recipe distributes no third-party source archive or binaries.
