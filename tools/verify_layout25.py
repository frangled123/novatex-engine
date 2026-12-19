#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Observe the stock and opt-in decoder chains independently on identical replacements."""
import gzip
import os
from pathlib import Path
from time import monotonic_ns

if __package__:
    from . import verify_native24 as native, study25
else:
    import verify_native24 as native
    import study25

need, v = native.need, native.v
MODES = ("stock", "N", "Z", "NZ")


def replacements(packed):
    raw = gzip.decompress(packed)

    def flip(pos):
        return packed[:pos]+bytes([packed[pos] ^ 1])+packed[pos+1:]

    yield "initial", packed
    yield "header", flip(4)
    yield "transparent", raw
    yield "crc", flip(-8)
    yield "lost-trailer", packed[:-4]
    yield "short-image", gzip.compress(raw[:-4], mtime=0)
    yield "extra-word", gzip.compress(raw+bytes(4), mtime=0)
    yield "extra-member", packed+gzip.compress(bytes(4), mtime=0)
    yield "restored", packed


def invoke(work, env, exe, mode, extra):
    flags = env.copy()
    if "N" in mode:
        flags.update(NOVATEX_LAYOUT="1", **extra)
    if "Z" in mode:
        flags["NOVATEX_INFLATE"] = "1"
    # The PDF trailer ID includes the absolute directory. Recreate the
    # same empty location for every arm so a byte match is meaningful.
    live = work/"current"
    live.mkdir()
    try:
        before = monotonic_ns()
        p = v.common.invoke(exe, live, flags, br"\documentclass{article}\begin{document}Loader.\end{document}")
        elapsed = monotonic_ns()-before
        pdf = live/"main.pdf"
        need((p.returncode == 0) == pdf.is_file(), "Partial publication")
        layout = native.layout_record(p.stderr) if b"NVLAYOUT " in p.stderr else None
        inflate = [s.decode() for s in p.stderr.splitlines() if s.startswith(b"NVINFLATE ")]
        messages = [s.decode() for s in p.stderr.splitlines() if s.startswith(b"NovaTeX ")]
        return dict(exit=p.returncode, pdf=v.g.sha(pdf) if pdf.exists() else None, ns=elapsed,
                    layout=layout, inflate=inflate, messages=messages)
    finally:
        v.lab.reset(live)


def validate(name, runs, reference):
    need(list(runs) == list(MODES), "Missing chain")
    original = name in ("initial", "restored")
    for mode, row in runs.items():
        need(row["ns"] > 0 and (row["exit"] == 0) == (row["pdf"] is not None)
             and (row["pdf"] is None or row["pdf"] == reference), "Unexpected replacement output")
        adopted = original and "N" in mode
        need(bool(row["layout"]) == adopted and
             (not row["inflate"] or ("Z" in mode and not adopted)), "Mixed decoder")
        if "N" in mode:
            control = runs["Z" if mode == "NZ" else "stock"]
            need((row["exit"], row["pdf"]) == (control["exit"], control["pdf"]), "Wrong fallback result")
            if not adopted:
                need(row["messages"] == ["NovaTeX layout fallback source", *control["messages"]]
                     and row["inflate"] == control["inflate"], "Wrong fallback chain")
        if original or name in ("header", "transparent"):
            need(row["pdf"] == reference, "Lost valid format")
        if name in ("crc", "short-image", "extra-word") and "Z" in mode:
            need(row["exit"] and any(s.startswith("NovaTeX format rejected ") for s in row["messages"]),
                 "Decoder accepted corrupt input")


def check(args, build=native.build, extra=None):
    root, twins = args.checkpoint.resolve(), args.twins.resolve()
    info = build.verify(twins, root)
    need(info["audit"], "Use the audit build")
    out = native.build.native.destination(args.output)
    result = dict(binary=info["binary"], stock=info["erased"], switches=extra or {},
                  layout=info["layout"], link_ns=info["link_ns"], cases={})
    with v.lab.lab(args, out) as (work, setup, trees):
        need(v.g.sha(setup["stock"]) == info["erased"], "Foreign stock")
        path = work/"lualatex.fmt"
        env = dict(trees.arms["B"], TEXFORMATS=str(work))
        for name, payload in replacements((twins/"formats/lualatex.fmt").read_bytes()):
            fresh = path.with_suffix(".new")
            fresh.write_bytes(payload)
            os.utime(fresh, (1234567890, 1234567890))
            fresh.replace(path)
            rows = result["cases"][name] = {}
            for mode in MODES:
                exe = setup["stock"] if mode == "stock" else root/"checkpoint"
                rows[mode] = invoke(work, env, exe, mode, extra or {})
            study25.save(out/"chains.json", result)
            print(name, [r["exit"] for r in rows.values()], flush=True)
            validate(name, rows, result["cases"]["initial"]["stock"]["pdf"])
    need(build.verify(twins, root) == info, "Changed decoder")


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.add_argument("--checkpoint", type=Path, required=True)
    check(parser.parse_args())
