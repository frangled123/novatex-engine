#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Reproduce the post-review integrated V2 functional matrix. No speed estimates."""
import json
from pathlib import Path

if __package__:
    from . import verify_v2 as v
else:
    import verify_v2 as v


def run(args):
    out = v.build_v2.native.destination(args.output)
    results = {}
    with v.lab.lab(args, out) as (work, setup, trees):
        live = work/"project"
        versions = [{"main.tex": src} for src in
                    (v.NESTED, v.NESTED.replace(b"north", b"coast").replace(b"east", b"dawn"))]
        refs = []
        for files in versions:
            proof, row = v.measure(setup, trees, live, "main.tex", files)
            refs.append((proof, row["evidence"]))
        v.need(refs[0][0][0]["pages"] != refs[1][0][0]["pages"], "Invisible edit")
        v.lab.reset(live)
        for audit, directory in ((True, args.audit.resolve()), (False, args.ordinary.resolve())):
            build = v.build_v2.verify(args.twins.resolve(), directory)
            v.need(build["audit"] == audit, "Wrong binary role")
            exe = directory/"novatex-v2"
            rows = []
            results["audit" if audit else "ordinary"] = dict(build=build, rows=rows)
            for modules in ("C", "D", "CD", "ABCD", ""):
                with v.v2_state.Session(modules) as session:
                    for files, (ref, evidence) in zip(versions, refs, strict=True):
                        _, row = v.measure(dict(setup, session=session, stock=exe), trees, live,
                                           "main.tex", files, exe=exe if audit else None,
                                           modules=modules, ref=ref)
                        v.need(row["evidence"] == evidence and row["bytes"] == "identical", "Mismatch")
                        info = v.summary(row)
                        if audit and "C" in modules:
                            v.need(all(x["C"][4] for x in info["trace"]), "Missing C calls")
                        if audit and "D" in modules:
                            v.need(info["trace"][-1]["D"][8] > 0, "Missing D calls")
                        rows.append(dict(modules=modules, **info))
                        print(audit, modules or "off", row["bytes"], row["passes"], flush=True)
                v.lab.reset(live)
            v.need(v.build_v2.verify(args.twins.resolve(), directory) == build, "Changed V2")
    (out/"result.json").write_text(json.dumps(results))


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--ordinary", type=Path, required=True)
    run(parser.parse_args())
