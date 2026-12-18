#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compare resumed, retained, and clean LuaHBTeX passes in the same lab."""
import json
from pathlib import Path
import re

if __package__:
    from . import build_checkpoint as build, checkpoint, checkpoint_corpus as corpus, v2_integration as controls
else:
    import build_checkpoint as build
    import checkpoint
    import checkpoint_corpus as corpus
    import v2_integration as controls

v, g, need = controls.v, controls.g, controls.need


def check_execution(sample):
    if "reason" in sample:
        need(not sample["resume"], "Fallback claimed a hit")
        return
    old, lines, pages, new, current, shipped = sample["execution"]
    need(new > 0 and current >= 0 and shipped >= 0, "No new execution")
    boundary = sample["boundary"]
    if boundary and boundary.get("initial"):
        need(not any((lines, pages, boundary["lines"], boundary["pages"])) and
             sample["resume"] == 1 and sample["changed_byte"] is None and
             boundary["pos"] > 0, "Unowned initialization")
    elif boundary:
        need(old > 0 and lines == boundary["lines"] and pages == boundary["pages"]
             and sample["resume"] > 0, "False prefix")
    else:
        need(not any((old, lines, pages, sample["resume"])), "Unowned state")


def compare(root, setup, trees, directory, project, report, bodies=False, executor=checkpoint.Executor):
    key, group, entry, edits = project
    live = root/"current"
    clean, retained = [], []
    report.update(group=group, entry=entry, rows=[], completed=False)
    for arm in ("clean", "stock", "checkpoint"):
        with executor(directory, setup["stock"], bodies=bodies) as runner:
            for i, (label, files) in enumerate(edits):
                item = dict(arm=arm, edit=label, revision=g.corpus.revision(files))
                report["rows"].append(item)
                if arm == "checkpoint":
                    ref, evidence = retained[i]
                    _, row = v.measure(dict(setup, stock=directory/"checkpoint", executor=runner),
                                       trees, live, entry, files, ref=ref)
                    for sample in row["samples"]:
                        check_execution(sample)
                        if bodies and sample.get("reason") in (None, "no-aux", "no-boundary"):
                            need(sample["spans"][0] > 0, "Missing Token execution")
                    need(row["evidence"] == evidence, f"Changed reads, writes or warning at {key} {label}")
                else:
                    proof, row = v.measure(setup, trees, live, entry, files)
                    if arm == "clean":
                        clean.append(proof)
                        v.lab.reset(live)
                    else:
                        controls.dep.compare_clean(clean[i], proof)
                        need(clean[i][0]["generated"] == proof[0]["generated"], "Different generated files")
                        retained.append((proof, row["evidence"]))
                item.update(v.summary(row), samples=row["samples"], pdf=row["pdf_sha256"])
                if setup.get("receipts"):
                    item.update(inventory=row["raw_resources"],
                                **{k: row[k] for k in ("visual", "write_order", "generated", "warnings", "outputs")})
                print(key, arm, label, item["passes"], item["pages"], item["bytes"],
                      [s.get("execution", s.get("reason")) for s in row["samples"]], flush=True)
        if live.exists():
            v.lab.reset(live)
        if arm == "checkpoint":
            report["reap_ns"] = runner.reap_ns
    need(len({p[0]["pdf_sha256"] for p in clean}) > 1, "Invisible source edits")
    if key in ("logbook", "tide"):
        rows = {s["edit"]: s for s in report["rows"] if s["arm"] == "checkpoint"}
        for edit in (("tail", "body") if key == "logbook" else ("first", "external")):
            sample = rows[edit]["samples"][0]
            need(sample["resume"] and sample["execution"][0] > 0, "No execution reuse "+edit)
            if edit == "tail":
                need(sample["execution"][2] >= 10, "Did not skip sufficient pages")
    report["completed"] = True


def diagnosis(exc, live, stem):
    reason = controls.failure(exc, live, stem)
    log = live/(stem+".log")
    text = log.read_text(errors="replace") if log.exists() else str(exc)
    if match := re.search(r'The font "([^"\n]+)" cannot be found', text):
        return "missing-font-"+match[1]
    if match := re.search(r"File [^\w\n]?([\w.-]+)['’] not found", text):
        return "missing-input-"+match[1]
    if match := re.search(r"Overfull \\([hv])box.*?at lines? (\d+)", text):
        return "overfull-"+match[1]+"box-line-"+match[2]
    return reason


def failed_reference(root, setup, trees, directory, project, report, bodies, reason,
                     executor=checkpoint.Executor):
    """Retain first-build incompatibilities and force both other arms through them."""
    key, _, entry, edits = project
    live = root/"current"
    need(len(report["rows"]) == 1, "Unexpected failure after initial control")
    report["rows"][0]["outcome"] = reason
    for arm in ("stock", "checkpoint"):
        if live.exists():
            v.lab.reset(live)
        with executor(directory, setup["stock"], bodies=bodies) as runner:
            cfg = setup if arm == "stock" else dict(setup, stock=directory/"checkpoint", executor=runner)
            try:
                v.measure(cfg, trees, live, entry, edits[0][1])
            except RuntimeError as exc:
                why = diagnosis(exc, live, Path(entry).stem)
                need(why == reason, "Changed failure mode")
                report["rows"].append(dict(report["rows"][0], arm=arm, outcome=why))
            else:
                raise ValueError("Failed reference unexpectedly passed")
    v.lab.reset(live)
    report.update(completed=True, unsupported=reason)
    print(key, "retained failure across all three arms", reason, flush=True)


def run(args):
    directory = args.checkpoint.resolve()
    version = build.verify(args.twins.resolve(), directory)
    need(version["audit"], "Expected audit engine")
    out = build.native.destination(args.output)
    report = dict(build=version, bodies=args.bodies, results={}, completed=False)
    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            projects = [corpus.notebook(), *controls.trajectories(args), *corpus.frozen(args.docs)]
            if args.ams:
                projects.extend(corpus.supplement(args.docs, args.ams))
            for project in projects:
                if args.only and project[0] not in args.only:
                    continue
                data = report["results"][project[0]] = {}
                try:
                    compare(work, setup, trees, directory, project, data, args.bodies)
                except RuntimeError as exc:
                    reason = diagnosis(exc, work/"current", Path(project[2]).stem)
                    if reason == "unclassified" or len(data["rows"]) != 1:
                        raise
                    failed_reference(work, setup, trees, directory, project, data, args.bodies, reason)
                (out/"proof.json").write_text(json.dumps(report))
            need(not args.only or set(args.only) == set(report["results"]), "Unknown input")
            need(version == build.verify(args.twins.resolve(), directory), "Engine changed")
        report["completed"] = True
    finally:
        (out/"proof.json").write_text(json.dumps(report))


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--only", action="append")
    parser.add_argument("--bodies", action="store_true")
    parser.add_argument("--ams", type=Path)
    run(parser.parse_args())
