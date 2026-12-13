# Development environment

[中文版立项书](charter.zh-CN.md) · [Measurement protocol](../benchmarks/README.md) · [First task](https://github.com/frangled123/novatex-engine/issues/1)

## Start here

The only checkout required for the first milestone is `frangled123/novatex-engine` on `main`. Use a new branch for experiments. The reference harness uses Python 3.10 or newer and its standard library, TeX Live with LuaLaTeX and Poppler command-line tools. No service, port, account token or API key is required by the tests.

```sh
python3 -m unittest discover -s tests -v
python3 tools/bench.py --case all --candidate lualatex --runs 1 --output out/smoke.json
```

Choose a different output path on the next run. A successful check reports six cases, no differences, and at least two passes in the forward-reference case. A skipped Poppler test indicates an incomplete environment.

## Workspaces

| Platform | Preparation |
| --- | --- |
| macOS | Use MacTeX with the packages below and Poppler on PATH. Run the checks from the repository root. |
| Disposable Ubuntu 24.04 | Inspect `tools/setup-linux.sh` and run `sudo sh tools/setup-linux.sh` once. It installs system packages and obtains checksum-pinned XITS fonts and their OFL notice if needed. |
| Dev Containers | Open the included [container configuration](../.devcontainer/devcontainer.json) in an environment you control. It provisions Ubuntu at creation. |
| Codex Cloud | Associate this repository only. Use a disposable Linux environment with the dependencies above. For a root setup shell, use `sh tools/setup-linux.sh`. Verify both commands before publishing the configured environment. Keep runtime network access disabled for local fixtures. |
| Windows | Use Python 3.10+, TeX Live and Poppler on PATH. Replace `python3` with `py -3` as needed. Windows qualification remains open. |

Font provisioning uses the [upstream XITS revision](https://github.com/aliftype/xits/tree/e2c551983514dfb5e95cf5e6e5754ba9bae4a367). System package installation needs access to the configured Ubuntu repositories, and the font download uses raw.githubusercontent.com. Run only reviewed setup scripts with elevated privileges in a fresh workspace. The fixture run itself needs no network. No background provisioning or paid service is required to use a local installation.

## Initial task

Run [the edit benchmark](https://github.com/frangled123/novatex-engine/issues/1) separately with the installed LuaLaTeX.

```sh
python3 tools/bench_edits.py --runs 1 --output out/edits.json
```

Expect one seed build and six matching pairs. Inspect the middle edit for a two-to-three-page transition and the updated forward reference on page one. The [edit protocol](../benchmarks/README.md#real-edits) describes revision IDs, timings and preserved failure inputs. The original `--case all` command still covers the six fresh-project cases.

## Reference versus candidate

The CI workflow uses the Ubuntu distribution's TeX Live for a portability check. For development of engine patches, follow [upstream.json](../upstream.json) and the [technical plan](design.zh-CN.md). Record format, macro tree, fonts and tool versions together. Keep toolchains and test output outside the tracked tree. Do not replace the system executable or write generated formats into a user's regular installation.

The public Linux check uses a standard hosted runner with a read-only checkout and no persistent artifact uploads. A saved dev-container configuration is distinct from a running cloud machine. Check the chosen provider's billing settings before allocating compute.
