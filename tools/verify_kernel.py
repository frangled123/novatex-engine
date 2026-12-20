#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Differentially exercise the string allocator in a real, private TeX run."""
from pathlib import Path

if __package__:
    from . import build_kernel as build, measure25 as study
else:
    import build_kernel as build
    import measure25 as study

v, need = build.boot.v, build.need
POOL = study.BULK | {"NOVATEX_POOL": "1"}


def counters(raw, on=True):
    record = study.audit.policy.bulk.receipt(raw)
    line, = [r for r in raw.splitlines() if r.startswith(b"NVPOOL ")]
    stats = list(map(int, line.split()[1:]))
    need(record[0][:2] == [15385854, 217195] and record[1] == [21, 1018752] and
         stats[:4] == [int(on), 24108, 508641 if on else 0, 1 if on else 24108] and
         len(stats) == 5 and 0 < stats[-1] <= record[0][-1], "Wrong allocation record")
    return record, stats


def run(args):
    twins, root = args.twins.resolve(), args.checkpoint.resolve()
    binary = build.verify(twins, root)
    need(binary["audit"], "Use the diagnostic build")
    out = build.native.destination(args.output)
    report = dict(binary=binary["binary"], stock=binary["erased"], rows=[], complete=False)
    modes = {"withdraw": dict(POOL, NOVATEX_POOL="0"), "slab": POOL}
    with v.lab.lab(args, out) as (work, setup, trees):
        live = work/"current"
        for i, key in enumerate(("core", "cjk", "math", "drawing", "lua", "refs")):
            files = {"main.tex": (v.FIXTURES/f"cases/{key}.tex").read_bytes()}
            ref, stock = v.measure(setup, trees, live, "main.tex", files)
            v.lab.reset(live)
            order = list(reversed(modes)) if i % 2 else list(modes)
            if i == 0:
                order.extend(("invalid", "disabled"))
            for mode in order:
                flags = ({"invalid": dict(POOL, NOVATEX_POOL="x"),
                          "disabled": {"NOVATEX_POOL": "1"}} | modes)[mode]
                calls = []

                def execute(command, folder, env, stem, inputs):
                    sample, raw, end = v.study.execute(command, folder, env | flags, stem)
                    reasons = [r.decode() for r in raw.splitlines() if r.startswith(b"NovaTeX ")]
                    expected = {"invalid": ["NovaTeX pool fallback unsupported-mode"],
                                "disabled": ["NovaTeX pool fallback layout-disabled"]}
                    need(reasons == expected.get(mode, []) and (b"NVPOOL " in raw) == (mode != "disabled"),
                         "Unexpected pool selection "+str(reasons))
                    calls.append([sample["ns"], sample["rss"], reasons,
                                  counters(raw, mode == "slab") if mode != "disabled" else None])
                    return sample, raw, end

                _, row = v.measure(dict(setup, stock=root/"checkpoint", executor=execute), trees, live,
                                   "main.tex", files, ref=ref)
                need(row["bytes"] == "identical" and row["evidence"] == stock["evidence"] and
                     len(calls) == stock["passes"], "Changed output or passes")
                report["rows"].append([key, mode, stock["pdf_sha256"], stock["evidence"], calls])
                print(key, mode, len(calls), flush=True)
                study.study.save(out/"audit.json", report)
                v.lab.reset(live)
    need(build.verify(twins, root) == binary, "Build drift")
    report["complete"] = True
    study.study.save(out/"audit.json", report)


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.add_argument("--checkpoint", required=True, type=Path)
    run(parser.parse_args())
