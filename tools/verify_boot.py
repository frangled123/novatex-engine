#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Independent startup controls and differential checks in the closed lab."""
import json
from pathlib import Path
import subprocess
import tempfile

if __package__:
    from . import build_boot as build, verify_witness as verify
else:
    import build_boot as build
    import verify_witness as verify

v, need = build.v, build.need


def decode(raw):
    line, = [s for s in raw.splitlines() if s.startswith(b"NVBOOT ")]
    mode, patterns, captures, modules, size, declined = map(int, line.split()[1:])
    need(mode in (1, 2, 3) and (patterns, captures) in ((0, 0), (4, 489056)) and
         (modules, size) in ((0, 0), (7, 1334394)) and bool(patterns) == bool(mode & 1) and
         bool(modules) == bool(mode & 2) and not declined, "Incomplete startup path")
    return [mode, patterns, captures, modules, size]


class Active(verify.witness.Reviewed):
    def __call__(self, command, folder, env, stem, files):
        sample, raw, end = super().__call__(command, folder, dict(env, NOVATEX_BOOT="1"), stem, files)
        sample["startup"] = ("inherited" if sample["resume"] else "fresh") if sample["candidate"] else "off"
        if self.audit and sample["candidate"]:
            counts = decode(raw)
            need(counts[0] == 3, "Wrong bootstrap mode")
            if sample["resume"]:
                need(counts == self.boot, "Orphan startup prefix")
            else:
                self.boot = sample["boot"] = counts
        else:
            need(b"NVBOOT " not in raw, "Unrequested counters")
        return sample, raw, end


def mode_checks(work, setup, trees, directory):
    live = work/"current"
    text = br"""\documentclass{article}
\usepackage{fontspec,unicode-math}
\setmainfont[Ligatures=TeX]{Latin Modern Roman}
\setmathfont{Latin Modern Math}
\begin{document}
\directlua{
  assert(font.current() and font.getfont(font.current()))
  luatexbase.add_to_callback('pre_linebreak_filter',function(h) return h end,'probe')
}
office -- \textbf{field} \emph{file} \(\int_0^1 x^2 dx\)
\end{document}"""
    # This fixture asks for features outside the distribution's initial
    # cache. Materialize them before the same-cache differential check.
    warm, initial = v.measure(setup, trees, live, "main.tex", {"main.tex": text})
    results = {"populate": [initial["evidence"], initial["visual"], initial["passes"]]}
    v.lab.reset(live)
    for mode in (None, "", "0", "invalid", "M", "P", "1"):
        def execute(command, folder, env, stem, files):
            sample, raw, end = v.study.execute(command, folder, dict(env, NOVATEX_BOOT=mode) if mode else env, stem)
            if mode in ("M", "P", "1"):
                sample["boot"] = decode(raw)
                need(sample["boot"][0] == {"M": 2, "P": 1, "1": 3}[mode], "Detached mode")
            else:
                need(b"NVBOOT " not in raw and (b"NovaTeX startup fallback" in raw) == (mode == "invalid"),
                     "Changed startup defaults")
            return sample, raw, end

        files = {"main.tex": text}
        if mode is None:
            ref, record = v.measure(setup, trees, live, "main.tex", files)
            verify.delivery.g.check_warmup(warm, ref)
            row = record
        else:
            _, row = v.measure(dict(setup, stock=directory/"checkpoint", executor=execute),
                               trees, live, "main.tex", files, ref=ref)
            need(row["evidence"] == record["evidence"], "Changed startup evidence "+mode)
        name = "stock" if mode is None else mode or "default"
        results[name] = [row["evidence"], row["visual"], row["passes"], row.get("bytes"),
                         [s.get("boot") for s in row["samples"]]]
        print(name, results[name][2:], flush=True)
        v.lab.reset(live)
    return results


def run(args, factory=Active):
    directory = args.checkpoint.resolve()
    identity = build.verify(args.twins.resolve(), directory)
    need(identity["audit"], "Use audit build")
    out = build.native.destination(args.output)
    report = dict(build=identity, complete=False, results={})
    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            if args.modes:
                report["modes"] = mode_checks(work, setup, trees, directory)
            elif args.controls:
                verify.controls(work, setup, trees, directory, args, report, factory)
            else:
                for key, group, entry, _, history in verify.corpus.versions(args):
                    if key in args.only:
                        verify.check(work, setup, trees, directory, (key, group, entry, history),
                                     report["results"].setdefault(key, {}), factory=factory)
                        (out/"proof.json").write_text(json.dumps(report))
                need(set(args.only) == report["results"].keys(), "Missing project")
        need(build.verify(args.twins.resolve(), directory) == identity, "Changed build")
        report["complete"] = True
    finally:
        (out/"proof.json").write_text(json.dumps(report))


if __name__ == "__main__":
    parser = v.lab.arguments()
    for name in ("checkpoint", "tenkana", "ams", "manuals", "guides"):
        parser.add_argument("--"+name, type=Path, required=True)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--only", action="append")
    scope.add_argument("--modes", action="store_true")
    scope.add_argument("--controls", action="store_true")
    parser.add_argument("--guard", action="store_true", help="Linux private-tree dependency observer")
    args = parser.parse_args()
    if args.guard:
        if args.modes:
            parser.error("standalone startup modes have no holders")
        if __package__:
            from .dependencies import Efficient
        else:
            from dependencies import Efficient
        run(args, Efficient)
    else:
        run(args)
