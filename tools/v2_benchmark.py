#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Same-host Linux delivery experiment. The ordinary binaries contain no V2 counters."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile

if __package__:
    from . import novatex_v2 as host, v2_corpus, v2_dependencies as dep, v2_results as plan, verify_v2 as v
else:
    import novatex_v2 as host
    import v2_corpus
    import v2_dependencies as dep
    import v2_results as plan
    import verify_v2 as v

g, study, need, clock = v.g, v.study, v.need, host.clock


def publish(path, dest):
    data = path.read_bytes()
    host.checked(data)
    temp = dest.with_suffix(".tmp")
    with temp.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, dest)


def external(cmd, env, folder, entry, files, setup, trees, row, ref, target, trace):
    flags = ["--no-snapshots"] if row["arm"] == "plain" else []
    stem = Path(entry).stem
    pdf = folder/(stem+".pdf")
    args = [*cmd, *(["-v"] if trace else []), *flags, *g.base.TEX[:-1], entry]
    start = clock()
    g.stage(folder, files, False)
    with g.writes(folder, row):
        sample, raw, _ = study.execute(args, folder, env, stem)
    publish(pdf, target)
    row["ns"] = clock()-start
    if trace:
        events = g.base.trace(raw.decode(errors="replace"))
        row.update(events=events["events"], reason=events["reason"], decision=events["decision"])
    row["passes"] = row["write_closes"].get(stem+".pdf", 0)
    if trace:
        need(row["passes"] == events["passes"], "Inconsistent Tenkana pass count")
    need(row["passes"] or row["phase"] == "unchanged", "Skipped changed input")
    row["state"] = (g.base.observe(None, folder, setup["stock"]) or {}).get("rss", 0)*1024
    sample["order"] = study.read_order(trees, "B", folder, (folder/(stem+".fls")).read_bytes(),
                                        (folder/(stem+".log")).read_bytes())
    row["samples"] = [sample]
    g.recorded(folder, stem, files, setup["format"], row)
    row["raw_resources"], row["resources"] = row["resources"], sample["order"][0]
    row["outputs"] = g.output_counts(row, stem+".pdf")
    g.inspect(pdf, row, ref, "ordinary")
    need(not row["differences"], "External output differs: "+str(row["differences"]))


def run_arm(data, arm, block, phase, root, entry, files, reference, setup, trees,
            engine, session, tool, trace=False):
    folder = root/arm
    target = root/(arm+".pdf")
    row = dict(arm=arm, phase=phase, block=block, mode="B", write_order=[], state=0)
    start = clock()
    try:
        if arm in plan.EXTERNAL:
            external(tool, trees.arms["B"], folder, entry, files, setup, trees, row,
                     reference, target, trace)
        else:
            cfg = dict(setup, publication=lambda p: publish(p, target))
            if arm != "stock":
                cfg.update(stock=engine, session=session)
            study.trial(cfg, trees, folder, {"entry": entry}, files, row, reference)
            if session is not None:
                row["state"] = session.resident_bytes()
        need(g.sha(target) == row["pdf_sha256"], "Different publication")
        row["outcome"] = "ok"
    except (ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        row["ns"] = row.get("ns", clock()-start)
        issue = str(exc)
        if "Overfull \\vbox" in issue and "at line 13" in issue:
            row["outcome"] = "overfull-vbox-line-13"
        elif "not found" in issue or "I can't find file" in issue:
            row["outcome"] = "missing-input"
        elif row.get("differences"):
            row["outcome"] = "difference"
        else:
            row["outcome"] = "failed"
            print("Check", data["id"], arm, issue[-350:], flush=True)
    row["rss"] = max((s["rss"] for s in row.get("samples", [])), default=None)
    row["key"] = data["id"]
    row["revision"] = g.corpus.revision(files)
    if row["outcome"] == "ok":
        row["evidence"] = v.common.check.evidence(row)
    data["rows"].append({k: row[k] for k in ("arm", "phase", "block", "key", "state", "rss",
                         "revision", "ns", "passes", "events", "reason", "decision", "outcome",
                         "bytes", "differences", "evidence", "pages") if k in row})
    print(data["id"], block, phase, arm, row["outcome"], row.get("passes"),
          round(row["ns"]/1e6, 1), flush=True)
    return row


def clean_references(setup, trees, entry, pair, root, data):
    controls = []
    for i, files in enumerate(pair):
        row = dict(mode="B", write_order=[])
        try:
            # A rejected reference must also retire every auxiliary, input
            # and diagnostic before the next project starts.
            with tempfile.TemporaryDirectory(dir=root) as private:
                ref = study.trial(setup, trees, Path(private), {"entry": entry}, files, row)
        except RuntimeError as exc:
            data["reference_failure"] = "overfull-vbox-line-13" if (
                "Overfull \\vbox" in str(exc) and "at line 13" in str(exc)) else "failed"
            data["reference_ns"] = row.get("ns")
            return []
        controls.append(ref)
        data.setdefault("references", []).append([g.corpus.revision(files), row["pages"], row["ns"]])
    need(controls[0][0]["pages"] != controls[1][0]["pages"], "Invisible timed edit")
    return controls


def release(tool, env, root, entry, stock):
    elapsed = {}
    for arm in plan.EXTERNAL:
        folder = root/arm
        if not folder.is_dir():
            continue
        start = clock()
        subprocess.run([*tool, "--clean", "lualatex", entry], cwd=folder, env=env, check=True,
                       capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
        elapsed[arm] = clock()-start
        need(not g.base.snapshot_processes(folder, stock), "Residual snapshot")
    return elapsed


def block(work, setup, trees, engine, tool, data, index, label, entry, pair, refs, trace=False):
    with tempfile.TemporaryDirectory(dir=work) as folder, ExitStack() as stack:
        root = Path(folder)
        order = plan.schedule(index, int(label == 1))
        disabled = set()
        sessions = {}
        close = data.setdefault("close", {})[str(label)] = {}
        try:
            for i, phase in enumerate(plan.PHASES[:3 if refs else 1]):
                expected = None
                for arm in order[i]:
                    if trace and arm not in (*plan.EXTERNAL, "ABCD"):
                        continue
                    if arm in disabled:
                        continue
                    if arm in plan.NATIVE and arm != "stock" and arm not in sessions:
                        sessions[arm] = stack.enter_context(v.v2_state.Session("" if arm == "off" else arm))
                    files = pair[int(i == 2)]
                    reference = refs[int(i == 2)] if refs else None
                    if trace and arm == "ABCD" and refs:
                        _, r = v.measure(dict(setup, session=sessions[arm]), trees, root/arm, entry, files,
                                         exe=engine, modules=arm, ref=reference)
                        data.setdefault("paths", {})[phase] = [s["trace"] for s in r["samples"]]
                        continue
                    r = run_arm(data, arm, label, phase, root, entry, files, reference, setup, trees,
                                engine, sessions.get(arm), tool, trace)
                    if r["outcome"] != "ok":
                        disabled.add(arm)
                    elif arm in plan.NATIVE:
                        need(reference is not None, "Unexpectedly passed failed control")
                        expected = expected or r["evidence"]
                        need(r["evidence"] == expected, "Different native per-pass evidence")
        finally:
            for arm, session in sessions.items():
                start = clock()
                session.close()
                close[arm] = clock()-start
            close.update(release(tool, trees.arms["B"], root, entry, setup["stock"]))


def independent(work, setup, trees, engine, tool, data, index, entry, pair, refs):
    # A new directory and empty B/D for every arm. The separate v2_controls
    # cold-start test builds its own reference under an empty cache.
    for label in (0, 1):
        for arm in (("stock", "ABCD") if (label+index) % 2 == 0 else ("ABCD", "stock")):
            with tempfile.TemporaryDirectory(dir=work) as folder:
                root = Path(folder)
                with v.v2_state.Session("ABCD") as session:
                    run_arm(data, arm, label, "fresh-edit", root, entry, pair[1], refs[1],
                            setup, trees, engine, session if arm != "stock" else None, tool)


def run(args):
    twins, ordinary, audit = (p.resolve() for p in (args.twins, args.variant, args.audit))
    first, other = [v.build_v2.verify(twins, p) for p in (ordinary, audit)]
    need(not first["audit"] and other["audit"] and first["inputs"] == other["inputs"]
         and first["binary"] != other["binary"], "Use distinct ordinary and audit builds")
    output = v.build_v2.native.destination(args.output)
    engine = ordinary/"novatex-v2"
    report = dict(ordinary=first, audit=other, schedule=list(plan.ARMS), platform=platform.machine(),
                  executables=g.base.PACKAGE, groups=[], finished=False)

    def checkpoint():
        p = output/"part.json"
        p.write_text(json.dumps(report, separators=(",", ":")))
        os.replace(p, output/"result.json")

    try:
        with v.lab.lab(args, output) as (work, setup, trees):
            need(first["inputs"]["reference"] == g.sha(setup["stock"]), "Different pristine engine")
            tool = dep.existing(work, trees.arms["B"], setup["stock"], args.tenkana)
            report["trees"] = trees.indexes
            for index, (key, group, entry, revisions) in enumerate(v2_corpus.projects(args.docs, args.dist)):
                if args.only and key not in args.only:
                    continue
                data = dict(id=key, group=group, entry=entry, rows=[], index=index, finished=False)
                report["groups"].append(data)
                pair = [files for _, files in revisions[:2]]
                refs = clean_references(setup, trees, entry, pair, work, data)
                if refs:
                    block(work, setup, trees, audit/"novatex-v2", tool, data, index,
                          "observe", entry, pair, refs, True)
                    checkpoint()
                for label in range(2 if refs else 1):
                    block(work, setup, trees, engine, tool, data, index, label, entry, pair, refs)
                    checkpoint()
                if refs:
                    independent(work, setup, trees, engine, tool, data, index, entry, pair, refs)
                data["finished"] = True
                checkpoint()
            need(report["groups"] and (not args.only or set(args.only) == {g["id"] for g in report["groups"]}),
                 "Unknown project")
            need(first == v.build_v2.verify(twins, ordinary) and other == v.build_v2.verify(twins, audit)
                 and g.sha(Path(tool[0])) == g.base.PACKAGE, "Input changed during measurement")
        report["finished"] = True
    finally:
        checkpoint()


if __name__ == "__main__":
    parser = v.lab.arguments()
    for key in ("variant", "audit", "tenkana"):
        parser.add_argument("--"+key, type=Path, required=True)
    parser.add_argument("--only", action="append")
    run(parser.parse_args())
