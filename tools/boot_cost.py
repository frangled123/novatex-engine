#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Paired stateless starts on one ordinary binary. Separate cache populations."""
import json
from pathlib import Path
import tempfile

if __package__:
    from . import arena_benchmark as prior, build_boot as build
else:
    import arena_benchmark as prior
    import build_boot as build

v, need = build.v, build.need
MODES = ("stock", "off", "P", "M", "L")
WARM = ("caption", "tide", "long", "newsletter", "bulletin")
COLD = ("caption",)


def standalone(mode, *, inflate=False, bodies=False):
    need(mode in ("0", "P", "M", "1"), "Unknown startup mode")

    def execute(command, folder, env, stem, files):
        flags = {}
        if mode != "0":
            flags["NOVATEX_BOOT"] = mode
        if inflate:
            flags["NOVATEX_INFLATE"] = "1"
        if bodies:
            flags["NOVATEX_TOKEN_BODIES"] = "1"
        result = v.study.execute(command, folder, env | flags, stem)
        need(not any(key in result[1] for key in (b"NVBOOT ", b"NVINFLATE ", b"NVARENA ",
                 b"NVSPAN ", b"NovaTeX startup fallback", b"NovaTeX format fallback",
                 b"NovaTeX span fallback")), "Instrumented or unavailable module")
        return result
    return execute


def run(args):
    twins, directory = args.twins.resolve(), args.checkpoint.resolve()
    version = build.verify(twins, directory)
    need(not version["audit"], "Timing with probes")
    out = build.native.destination(args.output)
    report = dict(build=version, complete=False, arms=MODES, rows=[])
    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            corpus = {p[0]: p for p in prior.corpus.versions(args)}
            for n, key in enumerate((*WARM, *COLD)):
                _, _, entry, versions, _ = corpus[key]
                empty = n >= len(WARM)
                initial = versions[0][1]
                config = trees.arms["B"]
                group = dict(id=key)
                if empty:
                    (reference,), cache = prior.empty_reference(work, setup, trees, entry, initial, group)
                else:
                    reference, _, _ = prior.delivery.cache.clean(setup, trees, work, entry, initial)
                try:
                    for block in (0, 1):
                        with tempfile.TemporaryDirectory(dir=work) as tmp:
                            for phase in range(1 if empty else 2):
                                order = prior.plan.schedule(n, block, MODES)[phase]
                                rows = []
                                for arm in order:
                                    view = trees
                                    if empty:
                                        cache[0].mkdir()
                                        view = prior.delivery.cache.EmptyCache(trees, cache[0])
                                    runner = (None if arm in ("stock", "off") else
                                              standalone("1" if arm == "L" else arm))
                                    row = prior.delivery.request(group, block, ("first", "again")[phase], arm,
                                                                 Path(tmp), setup, view, entry, initial,
                                                                 reference, runner, (directory, directory))
                                    rows.append(row)
                                    if empty:
                                        need(row.get("final_read") == cache[1] and row.get("evidence") == cache[2],
                                             "Different cold cache inputs")
                                        v.lab.reset(cache[0])
                                prior.plan.verified(rows)
                                same = rows[0]
                                report["rows"].append(dict(id=key, cold=empty, block=block, phase=phase,
                                    revision=same["revision"], visual=same["visual"], pages=same["pages"],
                                    evidence=same["evidence"], read=same["final_read"], writes=same["write_order"],
                                    results=[[r["arm"], r["ns"], r["rss"], r["bytes"],
                                              [p[0] for p in r["passes_detail"]]] for r in rows]))
                                print(key, empty, block, phase, [(r["arm"], round(r["ns"]/1e6))
                                                                for r in rows], flush=True)
                finally:
                    trees.arms["B"] = config
        need(version == build.verify(twins, directory), "Build changed")
        report["complete"] = True
    finally:
        (out/"cost.json").write_text(json.dumps(report))


if __name__ == "__main__":
    p = v.lab.arguments()
    for name in ("ams", "manuals", "guides", "checkpoint"):
        p.add_argument("--"+name, type=Path, required=True)
    run(p.parse_args())
