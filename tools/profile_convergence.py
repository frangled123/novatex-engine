#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Profile the pinned stock Lua initialization during complete first deliveries."""
import json

if __package__:
    from . import verify_continuation as project, review_lua_startup as init
else:
    import verify_continuation as project
    import review_lua_startup as init


def run(args):
    v = project.audit.v
    out = project.build.native.destination(args.output)
    rows = []
    with v.lab.lab(args, out) as (work, setup, trees):
        projects = [project.project_corpus.field(), project.audit.corpus.notebook(),
                    *project.audit.controls.trajectories(args)]
        for name, _, entry, history in projects:
            if name not in ("long", "field", "logbook", "tide"):
                continue
            ref = None
            for arm in ("stock", "on"):
                cfg = dict(stock=setup["stock"], env=trees.arms["B"], stamp=dict(format=setup["format"]),
                           probe=args.probe.resolve()/"diagnostic")
                row = dict(name=name, mode=arm, write_order=[])
                rows.append(row)
                live = work/"profile"
                ref = init.trial(cfg, row, live, entry, history[0][1], ref)
                print(name, arm, row["ns"], [s["trace"]["total"] for s in row["samples"] if "trace" in s])
                v.lab.reset(live)
    (out/"profile.json").write_text(json.dumps(dict(phases=init.trace.PHASES, rows=rows)))


if __name__ == "__main__":
    run(project.audit.v.lab.arguments().parse_args())
