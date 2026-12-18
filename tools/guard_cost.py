#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Measure the complete wait and guard components on identical ABZL engines."""
from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
from time import monotonic_ns as clock

if __package__:
    from . import dependencies, boot_cost
else:
    import dependencies
    import boot_cost

build, v, need = boot_cost.build, boot_cost.v, boot_cost.need
prior = boot_cost.prior
ARMS = ("stock", "ABZL", "ABZLD")
CASES = ("tide", "field", "caption", "long", "configuration")


class Strict(dependencies.Efficient):
    idle_probes = False


def block(work, setup, trees, directory, entry, versions, refs, group, number):
    record = dict(rows=[], session={})
    with tempfile.TemporaryDirectory(dir=work) as tmp, ExitStack() as stack:
        root = Path(tmp)
        runners = {"stock": None}
        for i, order in enumerate(prior.plan.schedule(group["index"], number, ARMS)):
            rows = []
            for arm in order:
                if arm not in runners:
                    before = clock()
                    fast = Strict if group["strict"] else dependencies.Efficient
                    factory = fast if arm.endswith("D") else dependencies.verify_boot.Active
                    runners[arm] = stack.enter_context(factory(directory, setup["stock"]))
                    record["session"][arm] = [clock()-before]
                runner = runners[arm]
                row = prior.delivery.request(group, number, prior.plan.PHASES[i], arm, root, setup, trees,
                                             entry, versions[i][1], refs[i], runner, (directory, directory))
                rows.append(row)
                if runner:
                    samples = runner.history[-row["passes"]:]
                    need(len(samples) == row["passes"], "Missing wait sample")
                    row["guard"] = [[s["guard"], s.get("validation"), s["loader"], s["startup"],
                                     s.get("retired")] for s in samples]
            prior.plan.verified(rows)
            record["rows"].append(dict(receipt=[rows[0][k] for k in ("evidence", "visual", "final_read", "write_order")],
                arms=[{k: r[k] for k in ("arm", "ns", "rss", "guard_ns", "passes_detail", "guard", "idle",
                                         "publish_ns", "bytes") if k in r} for r in rows]))
            print(group["id"], number, i, [(r["arm"], round(r["ns"]/1e6), round(r["guard_ns"]/1e6))
                                            for r in rows], flush=True)
        for arm, runner in runners.items():
            if runner:
                before = clock()
                runner.close()
                record["session"][arm].extend([clock()-before, runner.reap_ns])
    return record


def run(args):
    twins, directory = args.twins.resolve(), args.checkpoint.resolve()
    version = build.verify(twins, directory)
    need(not version["audit"], "Timing with probes")
    out = build.native.destination(args.output)
    report = dict(engine=version["binary"], complete=False, cases=[])
    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            projects = {p[0]: p for p in prior.corpus.versions(args)}
            for i, name in enumerate(CASES):
                _, label, entry, versions, _ = projects[name]
                group = dict(id=name, index=i, kind=label, blocks=[], strict=args.strict)
                report["cases"].append(group)
                refs = prior.delivery.references(work, setup, trees, entry, versions, group)
                need(len(refs) == 4, "Missing references")
                for number in (0, 1):
                    group["blocks"].append(block(work, dict(setup, exact=True), trees, directory,
                                                  entry, versions, refs, group, number))
        need(build.verify(twins, directory) == version, "Changed measurement binary")
        report["complete"] = True
    finally:
        (out/"cost.json").write_text(json.dumps(report))


if __name__ == "__main__":
    parser = v.lab.arguments()
    for name in ("checkpoint", "ams", "manuals", "guides"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--strict", action="store_true", help="Also invalidate on complete idle cache probes")
    run(parser.parse_args())
