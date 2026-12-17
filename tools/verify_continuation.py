#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
import json
from pathlib import Path

if __package__:
    from . import build_continuation as build, continuation, project_corpus, verify_checkpoint as audit
    from . import verify_runs
else:
    import build_continuation as build
    import continuation
    import project_corpus
    import verify_checkpoint as audit
    import verify_runs


def run(args):
    v, need = audit.v, audit.need
    directory = args.checkpoint.resolve()
    info = build.verify(args.twins.resolve(), directory)
    need(info["audit"], "Use an audit binary")
    out = build.native.destination(args.output)
    report = dict(build=info, results={}, completed=False)
    executor = continuation.Startup if args.startup else continuation.Project
    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            projects = [project_corpus.field(), audit.corpus.notebook(),
                        *audit.controls.trajectories(args), *audit.corpus.frozen(args.docs)]
            if args.ams:
                projects.extend(audit.corpus.supplement(args.docs, args.ams))
            for project in projects:
                key = project[0]
                if args.only and key not in args.only:
                    continue
                item = report["results"][key] = {}
                try:
                    audit.compare(work, setup, trees, directory, project, item, args.bodies,
                                  executor)
                except RuntimeError as exc:
                    why = audit.diagnosis(exc, work/"current", Path(project[2]).stem)
                    if why == "unclassified" or len(item["rows"]) != 1:
                        raise
                    audit.failed_reference(work, setup, trees, directory, project, item,
                                           args.bodies, why, executor)
                for row in item["rows"]:
                    for sample in row.get("samples", []):
                        verify_runs.combined(sample)
                if key == "field":
                    if args.startup:
                        first = next(r for r in item["rows"] if r["arm"] == "checkpoint")
                        need(any((s.get("boundary") or {}).get("initial") for s in first["samples"]),
                             "No initialization reuse on consecutive passes")
                    samples = {r["edit"]: r["samples"][0] for r in item["rows"] if r["arm"] == "checkpoint"}
                    for name in ("tail", "image", "references", "middle"):
                        s = samples[name]
                        need(s["resume"] and s["execution"][2] > 0, "No preceding pages "+name)
                    for name in ("package", "preamble"):
                        need(not samples[name]["resume"], "Changed initialization was skipped")
                (out/"proof.json").write_text(json.dumps(report))
            need(not args.only or set(args.only) == set(report["results"]), "Unknown project")
            need(info == build.verify(args.twins.resolve(), directory), "Build changed")
        report["completed"] = True
    finally:
        (out/"proof.json").write_text(json.dumps(report))


if __name__ == "__main__":
    parser = audit.v.lab.arguments()
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--only", action="append")
    parser.add_argument("--bodies", action="store_true")
    parser.add_argument("--startup", action="store_true")
    parser.add_argument("--ams", type=Path)
    run(parser.parse_args())
