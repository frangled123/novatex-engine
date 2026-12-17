#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Use one physical input path, retaining all successful and failed histories."""
import json
from pathlib import Path
import subprocess
import tempfile

if __package__:
    from . import bench_edits, novatex_v2 as host, v2_corpus, v2_dependencies as dep, verify_v2 as v
else:
    import bench_edits
    import novatex_v2 as host
    import v2_corpus
    import v2_dependencies as dep
    import verify_v2 as v

g, need = v.g, v.need


def trajectories(args):
    yield from v2_corpus.projects(args.docs, args.dist)
    edits = [(label, files) for label, files, _ in bench_edits.history()]
    yield "tide", "control", "main.tex", edits + [("undo", edits[-2][1]), ("redo", edits[-1][1])]


def failure(exc, live, stem):
    text = str(exc)
    log = live/(stem+".log")
    if log.is_file():
        text += "\n"+log.read_text(errors="replace")
    if "Overfull \\vbox" in text and "at line 13" in text:
        return "overfull-vbox-line-13"
    if "not found" in text or "I can't find file" in text:
        return "missing-input"
    return "unclassified"


def audit_project(work, setup, trees, engine, project, record):
    key, group, entry, edits = project
    live = work/"current"
    refs, same = [], []
    record.update(group=group, entry=entry, stages={}, revisions=[
        [label, g.corpus.revision(files)] for label, files in edits])
    for arm in ("clean", "retained", "ABCD"):
        rows = record["stages"][arm] = []
        enabled = arm == "ABCD"
        with v.v2_state.Session("ABCD") as session:
            for index, (label, files) in enumerate(edits):
                item = {"edit": label}
                rows.append(item)
                try:
                    if enabled:
                        ref = same[index][0] if len(same) > index else None
                        proof, row = v.measure(dict(setup, session=session), trees, live, entry,
                                               files, exe=engine, modules=arm, ref=ref)
                        need(ref is not None and row["evidence"] == same[index][1],
                             "Retained reads, writes or diagnostics differ")
                        for j, sample in enumerate(row["samples"]):
                            t = sample["trace"]
                            need(t["B"][0] == int(bool(index or j)) and
                                 (t["D"][8] > 0) == bool(index or j) and t["C"][4] > 0,
                                 "Incomplete execution path")
                        item["state"] = session.resident_bytes()
                    else:
                        proof, row = v.measure(setup, trees, live, entry, files)
                        if arm == "clean":
                            refs.append(proof)
                        else:
                            dep.compare_clean(refs[index], proof)
                            need(refs[index][0]["generated"] == proof[0]["generated"],
                                 "Clean and retained outputs differ")
                            same.append((proof, row["evidence"]))
                    item.update(v.summary(row), outcome="ok")
                except RuntimeError as exc:
                    item.update(outcome=failure(exc, live, Path(entry).stem))
                    if item["outcome"] == "unclassified":
                        raise
                    break
                finally:
                    print(key, arm, label, item.get("outcome"), item.get("passes"), item.get("pages"), flush=True)
                    if arm == "clean" and live.exists():
                        v.lab.reset(live)
        if live.exists():
            v.lab.reset(live)
    status = [[r["outcome"] for r in rows] for rows in record["stages"].values()]
    need(status[0] == status[1] == status[2], "Candidate-only failure")
    record["outcome"] = status[0][-1]
    if record["outcome"] == "ok":
        need(len(refs) == len(edits) and len({p[0]["pdf_sha256"] for p in refs}) > 1,
             "Missing changed output")
        if key == "long":
            need(len(refs[0][0]["pages"]) == 24, "Long document changed")
    record["finished"] = True


def delivery(work, setup, trees, engine):
    env = trees.arms["B"]
    fixtures = v.FIXTURES/"workloads"
    main = (fixtures/"bibliography.tex").read_bytes()
    bib = (fixtures/"sources.bib").read_bytes()
    initial = {"main.tex": main, "sources.bib": bib}
    changed = dict(initial, **{"sources.bib": bib.replace(b"eastern marsh", b"western marsh")})
    results = {}
    for name, exe, modules in (("stock", setup["stock"], ""), ("off", engine, ""), ("full", engine, "ABCD")):
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            root, output = Path(tmp)/"source", Path(tmp)/"published"
            g.stage(root, initial, False)
            rows = results[name] = []
            with host.Job(root, "main.tex", output, exe, env, modules) as job:
                for files in (initial, changed):
                    g.stage(root, files, False)
                    row = job.deliver(expected=g.corpus.revision(files))
                    pdf = job.target
                    commands = [r["tool"] for r in row["records"]]
                    need(commands.count("bibtex") == 1 and commands[-1] == "lualatex", "Wrong external step")
                    need(row["sha256"] == g.sha(pdf) and pdf.read_bytes() == (job.live/"main.pdf").read_bytes(),
                         "Published wrong bytes")
                    for r in row["records"]:
                        if r["tool"] == "lualatex" and modules:
                            v.check_trace(v.decode("\n".join(r["audit"]).encode(), None), modules)
                    proof = g.bp.daily.check_pdf(pdf)
                    proof.pop("pdf_sha256")
                    rows.append([row["revision"], g.digest(proof), host.auxiliary(job.live), commands])
                need(rows[0][1] != rows[1][1] and rows == results["stock"], "Different bibliography")
                before = g.sha(job.target)
                g.stage(root, {"main.tex": (v.check_tokens.FIXTURE/"error.tex").read_bytes()}, False)
                try:
                    job.deliver()
                    raise AssertionError("Published after TeX error")
                except RuntimeError as exc:
                    need("main.tex:9: Undefined control sequence" in str(exc), "Changed error location")
                need(job.session.closed and g.sha(job.target) == before, "Bad job damaged prior success")
                print(name, "bibliography edit, diagnostic, unchanged publication", commands, flush=True)

    for kind in ("timeout", "cancel", "stale", "conflict", "during-build"):
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            root, output = Path(tmp)/"source", Path(tmp)/"published"
            g.stage(root, {"main.tex": v.NESTED}, False)
            with host.Job(root, "main.tex", output, engine, env, "ABCD") as job:
                before = job.deliver()["sha256"]
                if kind == "conflict":
                    job.target.write_bytes(b"other owner")
                    before = g.sha(job.target)
                if kind in ("timeout", "cancel"):
                    g.stage(root, {"main.tex": br"\documentclass{article}\begin{document}"
                                  br'\directlua{local f=assert(io.open("busy.probe","wb"))'
                                  br' f:write("NV-BUSY") f:close()}\loop\iftrue\repeat'}, False)
                restore = None
                try:
                    if kind in ("cancel", "during-build"):
                        import signal
                        def stop(signum, frame):
                            if kind == "cancel":
                                raise KeyboardInterrupt
                            (root/"main.tex").write_bytes(main)
                        restore = signal.signal(signal.SIGALRM, stop)
                        signal.setitimer(signal.ITIMER_REAL, .3 if kind == "during-build" else 3)
                    job.deliver(timeout=3 if kind == "timeout" else 45,
                                expected="obsolete" if kind == "stale" else None)
                    raise AssertionError("Published after "+kind)
                except (KeyboardInterrupt, subprocess.TimeoutExpired, ValueError) as exc:
                    if kind == "cancel":
                        need(isinstance(exc, KeyboardInterrupt), "No cancellation")
                    elif kind == "timeout":
                        need(isinstance(exc, subprocess.TimeoutExpired), "No timeout")
                    else:
                        reason = {"conflict": "ownership", "stale": "Stale", "during-build": "during build"}[kind]
                        need(reason in str(exc), "Unexpected rejection")
                finally:
                    if restore is not None:
                        signal.setitimer(signal.ITIMER_REAL, 0)
                        signal.signal(signal.SIGALRM, restore)
                need(job.session.closed and g.sha(job.target) == before,
                     "Failed job published output")
                if kind in ("cancel", "timeout"):
                    need(b"NV-BUSY" == (job.live/"busy.probe").read_bytes(), "Not running")
                print(kind, "preserved publication", flush=True)
                results[kind] = "preserved"
    return results


def run(args):
    variant, twins = args.variant.resolve(), args.twins.resolve()
    build = v.build_v2.verify(twins, variant)
    need(build["audit"], "Use the audit engine")
    output = v.build_v2.native.destination(args.output)
    report = dict(build=build, records={}, finished=False)
    try:
        with v.lab.lab(args, output) as (work, setup, trees):
            need(build["inputs"]["reference"] == g.sha(setup["stock"]), "Wrong reference")
            engine = variant/"novatex-v2"
            if args.delivery:
                report["publication"] = delivery(work, setup, trees, engine)
            else:
                for project in trajectories(args):
                    if args.only and project[0] not in args.only:
                        continue
                    result = report["records"][project[0]] = {}
                    audit_project(work, setup, trees, engine, project, result)
                    (output/"result.json").write_text(json.dumps(report))
                need(report["records"] and (not args.only or set(args.only) == set(report["records"])),
                     "Unrecognized project")
            need(build == v.build_v2.verify(twins, variant), "Engine changed")
        report["finished"] = True
    finally:
        (output/"result.json").write_text(json.dumps(report))


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.add_argument("--variant", type=Path, required=True)
    parser.add_argument("--delivery", action="store_true")
    parser.add_argument("--only", action="append")
    run(parser.parse_args())
