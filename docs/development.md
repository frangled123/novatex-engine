# Development environment

[中文版立项书](charter.zh-CN.md) · [Measurement protocol](../benchmarks/README.md) · [First task](https://github.com/frangled123/novatex-engine/issues/1)

## Start here

The only checkout required for the first milestone is `frangled123/novatex-engine` on `main`. Use a new branch for experiments. The reference harness uses Python 3.10 or newer, TeX Live with LuaLaTeX and Poppler command-line tools. No service, port, account token or API key is required by the tests.

After system provisioning, install the [pinned PDF readers](../requirements-pdf.txt) from the checkout root as the regular user. Use a CPython installation with `venv` and a supported binary wheel for your platform.

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install --only-binary=:all: -r requirements-pdf.txt
```

Activate the virtual environment again in new shells. PyMuPDF (AGPL-3.0) reads glyphs and their geometry. pypdf (BSD-3-Clause) resolves PDF objects, links, outlines, page labels and structure roles. These dependencies are installed separately and run locally. Reports record their versions. A missing reader stops the check.

```sh
python3 -m unittest discover -s tests -v
python3 tools/bench.py --case all --candidate lualatex --runs 1 --output out/smoke.json
```

Choose a different output path on the next run. A successful check reports six cases, no differences, and at least two passes in the forward-reference case. A skipped Poppler test indicates an incomplete environment.

## Workspaces

| Platform | Preparation |
| --- | --- |
| macOS | Use current MacTeX with XITS Math, `unicode-math`, `longtable` and the packages in the [case list](../benchmarks/README.md). Install Poppler and a current CPython, for example with `brew install poppler python`. Verify `kpsewhich XITSMath-Regular.otf` in the active shell, then follow the virtual environment instructions. |
| Disposable Ubuntu 24.04 | Inspect `tools/setup-linux.sh` and run `sudo sh tools/setup-linux.sh` once. It installs system packages and obtains checksum-pinned XITS fonts and their OFL notice if needed. |
| Dev Containers | The [container configuration](../.devcontainer/devcontainer.json) provisions Ubuntu and creates `.venv`. Activate it before testing. |
| Codex Cloud | With preinstalled TeX, source the environment's activation script first. In the NovaTeX cloud layout run `. ../.novatex/activate.sh` from the checkout. Check `kpsewhich XITSMath-Regular.otf` and `pdfinfo -v`. The virtual environment needs no root access. With the pinned readers already available you can use that Python directly. |
| Windows | Use Python 3.10+, TeX Live and Poppler on PATH. Replace `python3` with `py -3` as needed. The [platform report](qualification.zh-CN.md) covers native x64 and the x64 tools under ARM64 emulation. |

Font provisioning uses the [upstream XITS revision](https://github.com/aliftype/xits/tree/e2c551983514dfb5e95cf5e6e5754ba9bae4a367). System package installation needs access to the configured Ubuntu repositories, and the font download uses raw.githubusercontent.com. Run only reviewed setup scripts with elevated privileges in a fresh workspace. The fixture run itself needs no network. No background provisioning or paid service is required to use a local installation.

## Edit benchmark

Run [the edit benchmark](https://github.com/frangled123/novatex-engine/issues/1) separately with the installed LuaLaTeX.

```sh
python3 tools/bench_edits.py --runs 1 --output out/edits.json
```

Expect one seed build and six matching pairs. Inspect the middle edit for a two-to-three-page transition and the updated forward reference on page one. The [edit protocol](../benchmarks/README.md#real-edits) describes revision IDs, timings and preserved failure inputs. The original `--case all` command still covers the six fresh-project cases.

## Reproducibility checks

For [issue 3](https://github.com/frangled123/novatex-engine/issues/3), verify that `bibtex --version` and `kpsewhich plain.bst` work in the same shell. Use the same Python environment and TeX tree throughout. The default Linux setup supplies both tools.

```sh
python3 tools/bench.py --case extended --candidate lualatex --output out/extended.json
python3 tools/bench_edits.py --only last --warmups 1 --runs 30 --dpi 120 --output out/last-30.json
```

The first command is also a CI correctness check. The second belongs on a quiet machine. It measures one defined edit repeatedly. Keep the environment header, manifest IDs, raw pairs and warmup separate from the summary. Before sharing any excerpts, follow the [interpretation and privacy notes](../benchmarks/README.md#reproducing-a-measurement).

## PDF diagnostics

The [semantic controls](../benchmarks/semantics/README.md) run in the normal unittest suite. They include a second-page mathematical symbol change, identical ink with different Unicode, navigation-only changes and cross-page table rows. A successful suite has no skips. Compare PDFs within the same renderer and font environment.

## Reference versus candidate

Use the [native twin build](native-build.md) for issue #4. It creates a pristine upstream executable, a separate `novatex` executable and one format in a new directory under `out/`. Only the distribution self-checks use the installed LuaLaTeX binary.

After verifying the unpatched pair, use the [phase timing procedure](profiling.md) for issue #5. It includes separate checks for default, disabled and enabled timing and measures overhead across balanced orders.

The [upstream comparison and decision record](review.zh-CN.md) describes the local Linux experiments with Tenkana, native phase counters and math font loading. Keep these serial trials separate from hosted CI. Report full convergence, unverified previews, independent audits, unchanged results and local redraws separately.

For the five-project profile and the isolated format reader experiment, see the [format read-ahead protocol](readahead.zh-CN.md). The [session checks](session.zh-CN.md) also cover invalidation, rearming and stale forward references after edits.

The [Linux session experiment](session.zh-CN.md) for issue #6 builds a separate candidate from the same pin. Its default worker mode accepts only the reviewed two-file project. Run it with a Rust compiler and the same TeX environment as the verified native pair.

Use `python3 tools/bench_field.py --output out/field` for the separate [four-file checks](session.zh-CN.md#中文数学与-tikz-的四文件实验). Rebuild the session candidate for the current source and keep the manager disabled for unreviewed projects. Record session creation, actual body edits, late data edits and early dependency fallback separately.

For [invalidation and publication checks](session.zh-CN.md#失效与成品保护), use the same verified builds and run `python3 tools/check_isolation.py --output out/isolation`. This command intentionally causes a TeX error and a nonconverging reference. Both must preserve the last verified result.

The [startup experiment](startup.zh-CN.md) for issue #8 uses a fresh copy of the pinned source and keeps the session experiment off. Its first-use probe separates empty and populated font caches. Run balanced full-project builds separately from profiling.

The [macro scanner experiment](macro-tokens.zh-CN.md) for issue #9 has its own build and switches. Compare the expansion log and the deliberate error before measuring a short macro loop and a complete survey report.

For the independent [single-token decoder](dispatch.zh-CN.md), start with the same Linux reference and GNU gprof. Reproduce its link before sampling. Build only the dispatch patch for the timed comparison. Keep profiling and the span experiment disabled, and report the reference, disabled switch and enabled switch separately.

The [line breaking experiment](linebreak.zh-CN.md) for issue #10 checks Lua callback mutations, node identity, breakpoints and rounded spacing. Measure all scans of a paragraph, including any rebuilds, in the full report trial.

The [history experiment](history.zh-CN.md) for issue #11 reuses a verified Linux session boundary after 20 shipped pages. Rebuild the optional session engine, then run `python3 tools/check_history.py --output out/history`. A change in the final section's page must propagate back to the contents and the first chapter. Every revision is checked against a fresh full build.

The CI workflow uses the Ubuntu distribution's TeX Live for a portability check. For development of engine patches, follow [upstream.json](../upstream.json) and the [technical plan](design.zh-CN.md). Record format, macro tree, fonts and tool versions together. Keep toolchains and test output outside the tracked tree. Do not replace the system executable or write generated formats into a user's regular installation.

## Independent projects

Run `python3 tools/bench_parallel.py --output out/parallel` after checking the native pair. Use `--installed` in a new directory for the platform self-check. The [parallel trial](parallel.zh-CN.md) documents worker counts, serial ordering controls, isolated page stream compression, resource sampling and balanced measurement blocks. Keep the mixed diagnostic batch separate from throughput results.

## Public CI and cross-platform policy

The [Protect main ruleset](https://github.com/frangled123/novatex-engine/rules/29441390) applies only to `main`. Use a PR for every change. Never push directly to `main`, force-push it or delete it. When retargeting a stacked PR to `main`, confirm that the GitHub Actions `pdf` job in `Reference PDF checks` passes for that PR against the new base. A result for the earlier base cannot establish that. The rule requires zero additional approvals. Keep each stage open for review. The portability matrix still runs according to scope and is not a required repository-wide check.

See the [platform matrix and reproduction guide](ci-platforms.zh-CN.md) for the reviewed labels, the free-use evidence, per-platform limitations and separate Windows ARM64 source and package procedures.

Apply this policy to every subsequent milestone, starting with the line breaking work. Keep the full Ubuntu 24.04 checks. Before scheduling any job, require the exact repository `frangled123/novatex-engine`, its numeric ID, public visibility and a false private flag in the event. Use literal, reviewed GitHub-hosted standard labels. Allow only read access to contents and disable credential persistence. Limit concurrency and job duration. Cancel superseded runs. Never enable larger runners, paid capacity, automatic top-ups, persistent Actions caches, artifact uploads, extra credentials or additional cloud resources.

Check [GitHub's public standard label table](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) and [billing rules](https://docs.github.com/en/billing/concepts/product-billing/github-actions) before adding a label. The existing Ubuntu job records dated log evidence via `tools/runner_policy.py`. Read the actual public section and billing clause together. A keyword match alone does not authorize a runner. Skip any unconfirmed label, document the reason and continue the confirmed free checks.

For relevant PRs, prioritize macOS 15 on Apple Silicon and Windows Server 2025 on x64. Expand to Ubuntu 24.04 ARM64, macOS 15 Intel, Windows 11 ARM64 and macOS 26 as the change warrants and availability permits. Confirm the actual OS, process architecture, compiler, TeX and PDF reader versions. Compare within each platform. Exercise Chinese, math, TikZ, structure, references, edited projects and diagnostic locations. Test the pinned, unmodified native reference and candidate early. Guard Linux-only process recovery and verify the complete-build fallback elsewhere.

Report each platform separately in the PR, with the exact commit, commands, dependencies and observed pass, failure, skip, unsupported feature or fallback. Shared runner elapsed times are operational evidence only. Keep each stage on its own unmerged PR for independent review.

## Platform qualification

The [platform qualification report](qualification.zh-CN.md) distinguishes native hosts, emulated tools, headless browser tests and the manual Safari procedure. Use `--darwin` for the optional macOS cross build and `--safari` only with a local operator and the actual Safari application. Open each temporary loopback URL once in a separate regular Safari window or a temporary regular profile. Keep the URLs local. Private browsing or browser policy can isolate Cache Storage across Workers. Repeated full downloads fail the check even when every PDF matches. Retry in a regular window using a fresh `--output` directory and leave privacy settings unchanged. Record the browser version and OS, and distinguish reviewer observations from fresh runs.

For opt-in trials, see [cold font discovery](font-index.zh-CN.md), [trusted chapter replay](session.zh-CN.md) and [native and browser memory measurements](memory.zh-CN.md). Report cold, general-cache and edit costs separately. Keep the Linux process-tree RSS samples, per-process peaks, WASM memory bounds and explicit copy counts separate. Failed low-memory trials require a verified full rebuild before reporting recovery.

## Release review

For the [Chinese mathematics course](mixing.zh-CN.md), run `python3 tools/check_mixing.py --twins out/twins --output out/course`. The short two-section edition runs in CI. Use `--size stress` manually to add 96 parameterized worksheets. Report the authored notes and generated stress expansion separately.

For the [long-form projects](../benchmarks/large/README.md), run `python3 tools/check_large.py --twins out/twins --output out/large`. Keep the original inputs immutable. Record the measured page and write counts, changed references and the exact failing file and line in each PR. Test-only faults are inserted into separate working copies.

Use a clean Linux checkout and the verified native build. Run `python3 tools/check_release.py --archive out/texlive-source.tar.gz --output out/review`. The [release checklist](release.zh-CN.md) includes the exact prerequisites, paired measurements, known differences, migration and rollback. Keep the [notice review](third-party.zh-CN.md) current. Review any change to the inputs or checksums in a separate PR. Recheck the final revision and all platform logs before making a release decision. Passing this command never tags, publishes or approves a release.

### Correctness checks within the Ubuntu time limit

The first native twin run primes the shared TeX cache serially. In the existing Ubuntu PDF job, `--suite-jobs 2` then overlaps independent correctness suites for the patched variants. Each suite still uses separate project directories and result files. Both workers must succeed before the verifier checks the complete set of reports. A failed worker prevents publication of `verified.json`. The command defaults to one worker and rejects parallel suite selection for timing trials. Do not use overlapping measurements or hosted runner timings for performance comparisons. The field probes use separate directories from the chapter and folio checks. The memory probe waits for both. Chromium and Firefox also run in separate processes with different profiles, loopback servers and report directories. The job waits for both exits and prints both logs. No additional runners, persistent caches or changes to the job timeout are required.

## Local developer preview

Use the [installation and CLI guide](cli.zh-CN.md) for a trusted, self-contained project in an existing TeX Live installation. Run `python3 tools/check_preview_install.py --output out/local-preview` to check the reproducible source archive, installation into a new private directory, isolated execution and removal. Keep the installer at the same revision. The archive contains no external binaries or fonts and requires the Python readers listed above. This test uses a clean prefix and the installed dependencies.

The default CLI builds two independent full copies. It writes to a separate, project-specific output directory only after checking convergence, recorded inputs, outputs and PDF semantics. A missing candidate or a mismatch triggers a fresh original build. The CLI does not opt in to session replay. Use only with trusted inputs which can safely be executed repeatedly. Do not install over a TeX distribution, publish a release, create a tag or upload the archive.

### Editor and whole-project controls

Use `--native` for ordinary typesetting and `--preview` for an unverified draft. Only opt into `--stable-session` with a stable, trusted installation. Keep draft output separate from the last audited document. Run `tools/bench_daily.py` and `tools/check_stable.py` for end-to-end timings. See the [Worker controls](memory.zh-CN.md) for the separate single-project review sequence, cross-project recovery and public-format tests.

The [canopy experiment](slots.zh-CN.md) uses an isolated patched build. The Linux job checks the previous argument build and the new callback build in separate trees. Each platform also runs the installed CLI on a fresh copy of the nine-page report. Run the full interleaved study and held-out lecture on a quiet local host. Report any unmeasured stage separately.

### Linux inline engine experiment

The opt-in `--preview --engine-session DIR` path accepts a trusted local `tools/build_session.py` build. Read the [prefix boundary, lifecycle and timing protocol](cli.zh-CN.md#导言结束处的引擎会话) before using it. Keep the stock reference and the candidate on the same source, flags, distribution, format and font cache. Do not ship the generated binary or its local installation record.

Run `python3 tools/check_inline.py --output out/inline` after building the session engine. The Linux PDF job overlaps this short correctness check with the independent isolation test. Use `--faults` in a separate local directory for destructive tests on scratch copies. Run `tools/bench_prefix.py` locally with one timing process at a time. Report cold and changed drafts, actual replay, invalidation, shutdown and independently verified output separately. Keep the platform matrix checking the installed fallback even on machines without the Linux backend. Do not infer speed or support for a different platform from those checks.

### Lua startup attribution

Run `python3 tools/check_lua_startup.py` with Python 3.10+ to check the [startup observations](../benchmarks/general/lua-startup.json). Use `--starts` for per-process times and percentages. The [study protocol and limits](lua-startup.zh-CN.md) describe the separate Linux x86-64 GCC O2 diagnostic, the stock controls and the stopping rule. Its collector is inactive by default and is absent from regular engine builds. The measured directory probes depend on the local TeX tree. Keep timing studies serial and local.

Run `python3 tools/check_texmf.py` to reproduce the [distribution tree comparison](texmf-index.zh-CN.md) from its de-identified measurements. The timed engine is unchanged. Only private, verified, read-only copies of distribution resources use the extra Kpathsea databases. Keep mutable project and user paths searchable. Shared CI validates the evidence without repeating the timing study.

### Isolated format restoration

Use `python3 tools/check_fmt_restore.py` to verify the [format restoration study](fmt-restore.zh-CN.md). Only the separate Linux x86-64 O2 candidate recognizes `NOVATEX_FMT_LEAVES=1`. Leave it unset or use `0` for the original reader. The patch is independent of the read-ahead and byte-order experiments. Use only the trusted local formats and private build trees described in the study. CI checks patch applicability, the standalone decoder where a compiler is available, and the recorded evidence. The timed candidate is built and run locally.

### Built-in LPeg spans

Use `python3 tools/check_lpeg_span.py` to reproduce the [LPeg span comparison](lpeg-span.zh-CN.md) from the de-identified observations. Only the isolated Linux x86-64 O2 candidate supports `NOVATEX_LPEG_SPAN=1`. An unset value or `0` retains the bitmap scan. Use the unmodified upstream build for the stock control. Keep the separate counting, sampling, branch audit and sanitizer builds out of timing runs. CI checks the patch against pristine source and verifies the recorded data. The actual candidate requires the local study described in the report.

### V2 research build

Use the [V2 instructions](v2.zh-CN.md) with a trusted, pristine O2 twin build. Keep `novatex-v2` separate from the original engine and the installed CLI. The optional Rust regions own real execution arrays. Run the context, failure and restart controls locally. A successful platform regression alone does not establish that the modified LuaHBTeX ran on that platform.

For a toolchain check, run `python3 tools/build_v2_abi.py`. Record the Rust host triple, C consumer result, any emulation and any skips separately from full-engine coverage. Use the [paired evaluation](v2-evaluation.zh-CN.md) for local measurements. Run `python3 tools/v2_analysis.py benchmarks/general/v2.json` to reproduce the aggregate checks without TeX. Keep the raw reports under `out/`. Never time the audit engine or combine shared CI timings across hosts.

### Live checkpoint experiment

The [live checkpoint and macro execution experiments](checkpoints.zh-CN.md)
and [paired delivery measurements](checkpoint-evaluation.zh-CN.md) require Linux
x86-64, a private lab and reviewed inputs. Keep the ordinary and audit binaries
separate. The installed command does not enable these paths.

The [multi-file continuation experiment](continuation.zh-CN.md) adds guarded
chapter input, initialization reuse during first-revision convergence and
continuous token runs. Use the same Linux lab. Keep Tenkana's control pipes
outside the shared TeX font cache. Run the [delivery checks](continuation-evaluation.zh-CN.md)
against both fresh and retained originals before collecting paired timings.
To recompute the published comparisons without TeX, run
`python3 tools/delivery_results.py --read benchmarks/general/delivery.json`.
Record full-engine runs separately from native toolchain tests and fallbacks.

The [macro frame experiment](frames.zh-CN.md) uses the pinned O2 pair and
the same disposable Linux lab. Keep diagnostics separate from timing.
The default executable and the previous build identities stay unchanged.
Follow the [ten-way delivery comparison](frame-evaluation.zh-CN.md) to check
the kernel with recovery disabled and alongside both recovery paths.
Use `python3 tools/frame_results.py --read benchmarks/general/frames.json`
to reproduce the paired statistics without a local engine build.

The [single-store engine](arena.zh-CN.md) is opt-in. Rebuild the pristine
control, check ordinary and audit identities separately, then compare the
numbered input, Lua witnesses, errors and parameter recycling with the same
reference. Do not use instrumented executions as timing samples.

The [bounded loader](arena-startup.zh-CN.md) uses the same descriptor and
an optional local libdeflate on Linux x86-64. Check the disabled paths,
corruptions, multi-member fallback, same-time replacement and joint
recovery with the audit build. Record the decoder identity separately.

Recompute the [twelve-way arena deliveries](arena-evaluation.zh-CN.md) with
`python3 tools/arena_results.py --read benchmarks/general/arena.json`.
Keep all previous histories, the extra independent repetition and the failed
Chinese empty-cache receipt. Record restored console prefixes separately
from new work. Run all timed arms serially after completing the audits.

For the [native layout, Unicode, macro dispatch and adaptive checkpoint
experiments](delivery24.zh-CN.md), verify the pinned Linux twins and the
stock-only source screen before measuring a candidate. Keep the original
ZL and ABZ controls. Each non-restoring pass must start a new process.
Recheck the recorded histories and paired estimates with
`python3 tools/results24.py benchmarks/general/delivery24.json`.

## Verified development preview

Run `python3 tools/develop.py --help` from the checkout. Use a trusted, self-contained project, the installed PDF readers, and a dedicated output path outside the input directory. The default and `--full` both use the installed LuaLaTeX. The optional `--profile` selects the [reviewed Linux experiment](delivery29.zh-CN.md) as a unit. No environment flag opts an installed user into recovery. Keep this command separate from the packaged draft preview.

The platform suite exercises a real installed fallback on each host. Keep the Linux-only imports and process controls behind the capability check. Report the installed-engine result, process architecture and checkpoint support separately on every subsequent milestone. Session verification includes independent clean and retained builds. Measure the candidate alone only through serial paired delivery trials after auditing it. Compare within one host. Leave the established hosted runner and billing restrictions in effect.

Recheck [round 25](delivery25.zh-CN.md), [round 26](delivery26.zh-CN.md), [round 27](delivery27.zh-CN.md), and [round 28](delivery28.zh-CN.md) before adopting an experimental module. Keep independently selected failures, all real edits, and the no-recovery controls. Only update the frozen checksums for a newly reviewed series.

The [round 30 macro experiment](delivery30.zh-CN.md) remains disabled. Compare a new execution path against the same binary with the path disabled and against the earlier binary. Report engine delivery, independent checks and time to a verified user result separately. Recompute the paired evidence with `python3 tools/stream_trials.py review benchmarks/general/round30`.
