# Three LuaLaTeX reproduction cases

[中文](README.zh-CN.md) · [Original observations](https://github.com/frangled123/novatex-engine/blob/bff58ee5dda0dc92561fa69de9ce79778fa3dc6d/benchmarks/general/round32/probes.json) · [Experiment protocol](https://github.com/frangled123/novatex-engine/blob/bff58ee5dda0dc92561fa69de9ce79778fa3dc6d/benchmarks/general/round32/README.md)

These small, original inputs isolate three behaviors observed in round 32 on Linux x86-64. The reference was LuaHBTeX 1.24.0. The comparisons used Tenkana 1.1.1, retex 2.11.0 and TeXres 0.7.10. Results can change with the version, driver and local assets.

Start each example from this directory in a POSIX shell with the relevant tools already installed. The commands use a new temporary directory for each experiment. Keep the same directory between edits of one experiment. Clean up your temporary directories after inspection. No NovaTeX build is required. The inputs use Lua to read or append local files. Inspect them first and keep shell escape disabled.

## 1. An input read through Lua

[Revision A](lua-read/A/) · [Revision B](lua-read/B/) · Evidence key `lua-read`

The main file stays unchanged. Only `level.dat` changes. Read the first word on the page after each request. This reference example needs LuaLaTeX and Poppler's `pdftotext`.

```sh
cases="$PWD"
work="$(mktemp -d)" || exit 1
cd "$work" || exit 1
cp "$cases/lua-read/A/control.tex" .
for rev in A B A
do
  cp "$cases/lua-read/$rev/level.dat" .
  lualatex -no-shell-escape -interaction=nonstopmode -halt-on-error control.tex || break
  pdftotext control.pdf -
done
cd "$cases"
```

- Expected sequence with the reference engine — **North → South → North**.
- In a fresh directory repeat the loop, replacing the compile line with `tenkana -v lualatex -no-shell-escape -interaction=nonstopmode -halt-on-error control.tex || break`. The recorded B request ran zero passes and kept North. The same thing happened with `--no-snapshots`.
- As a control, while B is present try `tenkana --force lualatex -no-shell-escape control.tex`. The recorded forced build displayed South. A PDF on disk alone does not establish that the current input was read.

## 2. Count writes as well as pages

[Revision A](writes/A/) · [Revision B](writes/B/) · Evidence keys `writes` and `mechanisms`

Each execution of the preamble appends **P** to `audit.events`. The body appends **B**. Each write closes the file. Compare only runs starting with an empty directory.

```sh
cases="$PWD"
work="$(mktemp -d)" || exit 1
cd "$work" || exit 1
cp "$cases/writes/A/"* .
for pass in 1 2
do
  lualatex -no-shell-escape -interaction=nonstopmode -halt-on-error control.tex || break
  cat audit.events
  printf '\n'
done
cd "$cases"
```

The reference shows `PB` after one pass and `PBPB` after two. In separate fresh copies of A, run one command per directory and inspect `audit.events`.

| Command | Recorded passes | Recorded events |
|---|---:|---|
| `retex --offline -no-shell-escape control.tex` | 2 | PBB |
| `RETEX_NO_SNAPSHOT=1 retex --offline -no-shell-escape control.tex` | 2 | PBPB |
| `tenkana -v lualatex -no-shell-escape control.tex` | 2 | PBB |
| `tenkana -v --no-snapshots lualatex -no-shell-escape control.tex` | 2 | PBPB |
| `texres -lualatex -no-shell-escape control.tex` | 1 | PB |

A shorter event sequence can reflect fewer passes or preamble reuse. Check both the pass count and the order of events. To test a body edit, replace only `note.tex` with B and then A, retaining the event log.

## 3. Inspect interim and final PDFs separately

[Revision A](later/A/) · [Revision B](later/B/) · Evidence keys `preview-dense`, `preview-default` and `preview-off`

Page 2 sets a Lua value. Page 10 prints it. For the baseline, run LuaLaTeX on each revision as `control.tex` and check page 10 with `pdftotext -f 10 -l 10 control.pdf -`. Expect **End North. → End South. → End North.**

Start the watch test in a new directory with an offline-ready retex installation.

```sh
cases="$PWD"
work="$(mktemp -d)" || exit 1
cd "$work" || exit 1
cp "$cases/later/A/control.tex" .
printf '%s\n' "$work" "$cases"
RETEX_CHECKPOINT_MS=1 retex --offline -no-shell-escape --message-format=json --watch control.tex
```

In another shell set `work` and `cases` to the two paths printed above, in that order. Wait for the initial `finished` event. Monitor `control.pdf` for replacements, saving each distinct version separately. Apply B with the following command. After the next `finished`, repeat with A in place of B. Stop the watcher with Ctrl+C.

```sh
cp "$cases/later/B/control.tex" "$work/next.tex" && mv "$work/next.tex" "$work/control.tex"
```

For each saved PDF, inspect all ten pages and record whether it appeared before or after `finished`. The [capture procedure](https://github.com/frangled123/novatex-engine/blob/bff58ee5dda0dc92561fa69de9ce79778fa3dc6d/tools/decision_probes.py#L86-L182) saves distinct versions with an EOF marker and inspects their page trees after the session.

With 1 ms checkpoint spacing, the recorded interim files for the edit and undo lacked page objects 3–10. The final files had all ten pages and the expected last line. Separate runs with the default settings and `RETEX_CHECKPOINTS=0` did not capture this issue. Capture timing matters. A missed intermediate version is inconclusive.

## Sharing a reproduction

Include engine versions, platform, exact invocation, changed input, pass count, observed text or events, and whether the file was provisional. Use only the minimal inputs relevant to the observation. Check the receiving project's contribution rules. These examples follow the repository's [GPL-2.0-or-later license](../LICENSE).
