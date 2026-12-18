#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Every old audit revision plus multi-edit continuations and frozen unseen documents."""
import json
import os
from pathlib import Path
import shutil
import subprocess

if __package__:
    from . import checkpoint_controls as controls, delivery_corpus as corpus, v2_controls
else:
    import checkpoint_controls as controls
    import delivery_corpus as corpus
    import v2_controls

review = corpus.review
audit = review.audit
v, g, need = audit.v, audit.g, audit.need


class Integrated(review.continuation.Startup):
    def __init__(self, directory, stock, *, bodies=True):
        super().__init__(directory, stock, bodies=bodies)


def check(work, setup, trees, directory, project, item, *, executor=Integrated, counters=review.verify_runs.combined):
    try:
        audit.compare(work, setup, trees, directory, project, item, True, executor)
    except RuntimeError as exc:
        why = audit.diagnosis(exc, work/"current", Path(project[2]).stem)
        if why == "unclassified" or len(item["rows"]) != 1:
            raise
        audit.failed_reference(work, setup, trees, directory, project, item, True, why, executor)
    for row in item["rows"]:
        for sample in row.get("samples", []):
            counters(sample)


def font():
    # Latin Modern, GUST Font License. Private copies, one unchanged name.
    src = br"""\documentclass{article}
\usepackage{fontspec}
\newfontfamily\heading[Path=assets/]{gauge.otf}
\begin{document}
{\heading River data at the last marker.}
\par The third survey recorded calm water.
\end{document}
"""
    versions = []
    for label, name, expected in (
            ("serif", "lmroman10-regular.otf", "1aa18cfefa58132c52ce5de70db1fd1154201c19cd2b2cdaffba4906a33e6852"),
            ("sans", "lmsans10-bold.otf", "a597b710326c1a8a2c7238d808e5d38711638a72a32383478db4829d63afd687")):
        path = Path(subprocess.check_output(["kpsewhich", name], text=True).strip())
        need(g.sha(path) == expected, "Changed font control")
        versions.append((label, {"main.tex": src, "assets/gauge.otf": path.read_bytes()}))
    return "fonts", "replacement", "main.tex", versions


def font_control(work, setup, trees, directory, args, report, *, executor=Integrated,
                 counters=review.verify_runs.combined):
    """Stage identical filesystem times for each revision in all arms.
    Reset only the lab copy of the writable cache between histories."""
    _, _, entry, versions = font()
    live, cache = work/"current", work/"cache"
    need(Path(trees.arms["B"]["TEXMFVAR"]) == cache, "Unexpected cache path")
    clean, same = [], []
    for arm in ("clean", "stock", "combined"):
        v.lab.reset(cache)
        shutil.copytree(args.twins/"cache", cache)
        rows = report[arm] = []
        with executor(directory, setup["stock"]) as runner:
            for index, (label, files) in enumerate(versions):
                g.stage(live, files, False)
                stamp = 1612245600 + index*10
                os.utime(live/"assets/gauge.otf", (stamp, stamp))
                view = v2_controls.EmptyCache(trees, cache)
                cfg = setup
                ref = None
                if arm == "combined":
                    cfg = dict(setup, stock=directory/"checkpoint", executor=runner)
                    ref = same[index][0]
                proof, row = v.measure(cfg, view, live, entry, files, ref=ref)
                record = view.record(live, entry, row)
                rows.append(dict(font=label, visual=row["visual"], samples=row["samples"], **record))
                if arm == "clean":
                    clean.append(proof)
                    v.lab.reset(live)
                elif arm == "stock":
                    controls.dep.compare_clean(clean[index], proof)
                    same.append((proof, record["proof"]))
                else:
                    need(record["proof"] == same[index][1], "Font pass drift")
                    for s in row["samples"]:
                        audit.check_execution(s)
                        counters(s)
                    if index:
                        sample = row["samples"][0]
                        need(not sample["resume"] and sample.get("reason") == "font-changed",
                             "Stale font holder")
                print(arm, label, row["visual"][:12], row.get("bytes"),
                      [s.get("reason", s.get("resume")) for s in row["samples"]], flush=True)
            need(rows[0]["visual"] != rows[1]["visual"], "Invisible font edit")
        if live.exists():
            v.lab.reset(live)


def safeguards(work, setup, trees, directory, args, report, *, executor=Integrated):
    controls.risks(work, setup, trees, directory, report, executor)
    report["package"] = controls.package_order(work, setup, trees, directory, executor)
    report["recorder"] = controls.recorder(work, setup, trees, directory, executor)
    report["cache"] = controls.cache_change(work, setup, trees, directory, executor)
    controls.lifetime(work, setup, trees, directory, report, executor)
    tool = controls.dep.existing(work, trees.arms["B"], setup["stock"], args.tenkana)
    report["negative"] = controls.dep.negatives(work, trees.arms["B"], tool)
    need(g.sha(Path(tool[0])) == g.base.PACKAGE, "External executable drift")


def cache_pair(work, setup, trees, args, report):
    """Compare two empty-cache originals without changing the timing oracle."""
    matches = [(name, entry, versions[0][1]) for name, _, entry, versions, _ in corpus.versions(args)
               if [name] == args.only]
    need(len(matches) == 1, "Select one known first revision")
    key, entry, files = matches[0]
    original, fresh = trees.arms["B"], work/"empty"
    trees.arms["B"] = dict(original, TEXMFVAR=str(fresh), TEXMFCACHE=str(fresh),
                           XDG_CACHE_HOME=str(fresh))
    pair = report["originals"] = []
    try:
        for _ in range(2):
            fresh.mkdir()
            ref, order, evidence = v2_controls.clean(setup, v2_controls.EmptyCache(trees, fresh),
                                                     work, entry, files)
            generated = {p.relative_to(fresh).as_posix(): g.sha(p) for p in fresh.rglob("*")
                         if p.is_file() and p.suffix in (".lua", ".luc")}
            if pair:
                g.check_warmup(first, ref)
            else:
                first = ref
            pair.append(dict(key=key, revision=g.corpus.revision(files), order=order,
                             generated=generated, **evidence))
            v.lab.reset(fresh)
    finally:
        trees.arms["B"] = original
    a, b = (item["generated"] for item in pair)
    report["changed"] = sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))
    print(key, "same original delivery, equal reads", pair[0]["proof"] == pair[1]["proof"],
          report["changed"], flush=True)


def run(args):
    directory = args.checkpoint.resolve()
    version = review.build.verify(args.twins.resolve(), directory)
    need(version["audit"], "Use an audit build")
    out = review.build.native.destination(args.output)
    report = dict(build=version, results={}, complete=False)
    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            if args.cache_pair:
                cache_pair(work, setup, trees, args, report)
            elif args.controls:
                safeguards(work, setup, trees, directory, args, report.setdefault("controls", {}))
            elif args.font:
                font_control(work, setup, trees, directory, args, report.setdefault("fonts", {}))
            else:
                for key, kind, entry, _, history in sorted(corpus.versions(args), key=lambda x: x[1] != "new"):
                    if args.only and key not in args.only:
                        continue
                    check(work, setup, trees, directory, (key, kind, entry, history),
                          report["results"].setdefault(key, {}))
                    (out/"proof.json").write_text(json.dumps(report))
                need(not args.only or set(args.only) == report["results"].keys(), "Unknown project")
            need(version == review.build.verify(args.twins.resolve(), directory), "Binary drift")
        report["complete"] = True
    finally:
        (out/"proof.json").write_text(json.dumps(report))


if __name__ == "__main__":
    parser = v.lab.arguments()
    for name in ("checkpoint", "tenkana", "ams"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--only", action="append")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--controls", action="store_true")
    mode.add_argument("--font", action="store_true")
    mode.add_argument("--cache-pair", action="store_true")
    options = parser.parse_args()
    if options.cache_pair and len(options.only or []) != 1:
        parser.error("--cache-pair needs one --only project")
    run(options)
