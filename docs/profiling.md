# Opt-in LuaHBTeX phase timing

This Linux experiment measures the time to a correct, complete PDF first. The engine trace helps explain which work to investigate. All three programs use the same pinned source, format, macro tree, compiler flags and font cache. No performance optimization is enabled.

## Build and validate

Finish the [unpatched twin checks](native-build.md) in the same activated environment. Keep that build and the verified source archive. Choose a new output directory for each command.

```sh
python3 tools/build_profile.py --archive out/texlive-source.tar.gz --jobs 4
python3 tools/profile_engine.py --output out/profile-checks
python3 tools/profile_engine.py --case core --warmups 1 --runs 30 --output out/profile-core
```

The builder verifies the archive again, extracts a third source tree, checks and applies [the timing patch](../patches/0001-phase-timing.patch), copies the [declarations](../engine/novatex-profile.h) and [collector](../engine/novatex-profile.inc), then uses the same native recipe. The input SHA-256 digests, order, binary, launchers, commands and baseline identity are in `out/profile/profile.json`. The pristine pair remains untouched. Use `--profile` and `--twins` to select other verified build directories.

The default launcher `out/profile/bin/default-lualatex` inherits `NOVATEX_PROFILE`. Unset or `0` disables collection. Set it to `1` to emit a single JSON record on standard error at shutdown. Other values leave timing disabled and issue a warning. `off-lualatex` and `on-lualatex` explicitly set the switch. To remove the instrumentation code entirely, invoke `out/twins/bin/reference-lualatex` or the unpatched candidate.

The validation command first checks for unsolicited output with the switch unset. Then it runs [all native controls](native-build.md#what-to-verify) twice, comparing each switch position with the original. Each case, warmup and edit pass must have the expected record count. An enabled trace must have ordered startup and shutdown events, and the final pass must ship the PDF's page count. BibTeX remains a separate timed process. Both modes check the same PDF and input evidence as the unpatched pair. A corrupt trace fails validation even when the PDF matches.

## Read the full-build experiment

Select one original, extended or semantic case per experiment. Each trial runs the unpatched reference, compiled-in but disabled instrumentation and enabled instrumentation once in fresh project directories. Six possible orders cycle in sequence. Thirty measured trials give each order five repetitions. The warmup runs separately. The harness checks each PDF against its reference and compares outputs across trials. A measured input manifest or read order change fails the experiment.

`timings.json` retains every trial and its order, sources, input digests, timing, memory, PDF evidence and function records. `checked.json` links the validated output to its profile build. Use the [paired bootstrap protocol](../benchmarks/README.md#reproducing-a-measurement) for the two median time differences. Keep negative values and all outliers.

| Summary | Unit and interpretation |
| --- | --- |
| `reference`, `off`, `on` | Complete elapsed milliseconds through convergence for each mode. Include startup, required reruns, bibliography, close and any collection or record parsing. Exclude PDF fingerprinting. |
| `off_minus_reference` | Incremental cost of compiling in disabled instrumentation, including call wrappers and branches |
| `on_minus_off` | Additional cost of recording and collecting timings on the same executable |
| `median_self_ms` | Median over trials of each function's exclusive time summed over all TeX passes |
| `median_preamble_ms` | Median elapsed time from entering `main_control` to the first expansion of the control sequence named `document`, summed over passes. This overlaps function measurements. |
| `median_unattributed_ms` | Elapsed time inside the native trace outside all instrumented calls, summed over passes and then summarized |

Shared CI only validates functionality. A single machine's measurements include scheduling noise, warm filesystem and font caches and the effects of `-O0`. Intervals describe this particular run. A difference interval spanning zero does not establish that collection has no cost.

## Event boundaries

The native collector uses `CLOCK_MONOTONIC` from just before `lua_initialize` to just after `lua_close`. It excludes process startup before that point, final trace serialization and process exit. Each `NOVATEX_PROFILE_V1` record contains nanosecond offsets. Each function reports calls, first entry, last exit, inclusive duration and self time after subtracting timed children. Nested calls can overlap. Do not add inclusive totals. The `main_control` self time includes interpreter work and any calls without their own counters.

| Native observation | Coverage |
| --- | --- |
| `lua_initialize`, `load_fmt_file`, `start_input` | Lua and option initialization, loading the format, and opening TeX inputs including the first line. A package continues executing after its input opens. |
| `document_ns`, `first_paragraph_ns` | First expansion of the named LaTeX macro and first subsequent outer vertical-mode `new_graf`. A heading can be the first paragraph. A pure longtable alignment can have no such paragraph. Zero denotes an absent marker. |
| `macro_call`, `tex_def_font` | Macro parameter matching and expansion setup, and the font definition command including nested callbacks in its inclusive duration |
| `luatokencall`, `luacall`, `luafunctioncall`, `do_run_callback` | Direct token-list Lua chunks, late Lua, registered functions and callback dispatch |
| `line_break`, `ship_out`, `wrapup_backend` | Paragraph breaking, physical page shipments excluding forms, and the final backend close |

These boundaries are observations of the public fixtures. A redefined macro, expansion in another context, a custom output routine or unobserved Lua work can change their meaning. They do not certify a recovery point. The collector has a fixed 1,024-entry stack for a single engine thread. A clock error, overflow or unbalanced unwind invalidates the trace. It records no document text, paths or control sequence names from user input. It does not support concurrent engine threads or non-POSIX clocks.
