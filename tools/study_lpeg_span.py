#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Qualify the fixed LPeg candidate, then run the predeclared screen without probes."""

import json
from pathlib import Path
import subprocess
import tempfile

if __package__:
    from . import bench_edits, check_lpeg_span as check, review_fmt_restore as common
    from . import review_lpeg_span as probe
else:
    import bench_edits
    import check_lpeg_span as check
    import review_fmt_restore as common
    import review_lpeg_span as probe

need, g, build = probe.need, probe.g, probe.build
KEY = "NOVATEX_LPEG_SPAN"
SETTINGS = check.prior.SETTINGS
SCRIPT = g.corpus.ROOT/"tests/lpeg_control.lua"


def audit(raw):
    need(b"fallback" not in raw, "Unexpected fallback")
    line, = [s for s in raw.splitlines() if s.startswith(b"NV17 audit ")]
    return list(map(int, line.split()[2:]))


def differential(work, env, setup, variant):
    base = None
    branch, costs = {}, []
    modes = dict(SETTINGS, default=None, unknown="unsupported")

    def run(exe, mode, cost=False):
        cfg = env.copy()
        if modes[mode] is not None:
            cfg[KEY] = modes[mode]
        if cost:
            cfg["NV17_COST"] = "1"
        return subprocess.run([exe, "--luaonly", SCRIPT], cwd=work, env=cfg,
                              capture_output=True, check=True, timeout=90)

    for mode in modes:
        names = ("stock",) if mode == "stock" else ("candidate", "audit")
        if mode in ("off", "on"):
            names += ("asan",)
        for name in names:
            p = run(setup["stock"] if mode == "stock" else variant/name, mode)
            if base is None:
                base = p.stdout
                need(b"checked\t34560\tevents\t512" in base, "Incomplete differential")
            need(base == p.stdout, "LPeg outputs or errors changed")
            err = p.stderr
            if mode == "unknown":
                marker = b"NovaTeX LPeg fallback unknown-setting\n"
                need(err.count(marker) == 1, "Wrong fallback reason")
                err = err.replace(marker, b"")
            if name == "audit":
                n, fast, searches, seen = branch[mode] = audit(err)
                need(n > fast and (0 < searches < fast and seen == 256 if mode == "on"
                                  else fast == searches == seen == 0), "Wrong path")
            else:
                need(not err, "Unexpected diagnostic or sanitizer failure")
    print("Matched LPeg cases, errors and effects", branch, flush=True)
    for order in check.orders(0):
        for mode in order:
            p = run(setup["stock"] if mode == "stock" else variant/"candidate", mode, True)
            rows = [list(map(int, line.split())) for line in p.stdout.splitlines()]
            need(not p.stderr and len(rows) == 8, "Unexpected local workload")
            costs.append([mode, *rows])
    return dict(script=g.sha(SCRIPT), output=g.corpus.checksum(base), branch=branch, costs=costs)


def edits(work, setup, trees, variant):
    live = work/"edits"
    history = list(bench_edits.history())
    refs, cases = {}, {}
    for name, files, _ in history:
        refs[name] = probe.study.trial(setup, trees, live, {"entry": "main.tex"}, files, dict(mode="B"))
        probe.reset(live)
    for arm in SETTINGS:
        for name, files, _ in history:
            row = {}
            common.delivered(setup, trees, variant, live, {"entry": "main.tex"}, files,
                             arm, row, refs[name], key=KEY)
            pdf = g.bench.fingerprint(live/"main.pdf", 144, include_words=True)
            text = [" ".join(p["words"]) for p in pdf["pages"]]
            refs_now = bench_edits.references(text, (live/"main.aux").read_text())
            page = 3 if b"Midday crossing" in files["main.tex"] else 2
            need(list(refs_now.values()) == [[page, page]]*3, "Forward reference")
            entry = [row["revision"], row["passes"], row["pages"], row["bytes"], row["evidence"]]
            need(cases.setdefault(name, entry) == entry, "Edit history diverged")
        print("Matched six edits", arm, flush=True)
        probe.reset(live)
    return cases


def controls(work, setup, trees, variant, census, args):
    data = differential(work, trees.arms["B"], setup, variant)
    # One additional real manuscript. Verify the instrumented branch counts
    # against the independent census, even for spans that match zero bytes.
    project, versions = next(probe.projects(args))
    live = work/"audit"
    ref = probe.study.trial(setup, trees, live, project, versions[0], dict(mode="B"))
    probe.reset(live)
    row = dict(mode="B")
    probe.study.trial(dict(setup, decode=lambda raw, inputs: audit(raw)), trees, live, project,
                      versions[0], row, ref, (variant/"audit", {KEY: "1"}))
    traces = data["real"] = [s["trace"] for s in row["samples"]]
    check.real_hits(census, traces)
    print("Matched real spans", traces, flush=True)
    data["semantics"] = common.semantics(work, trees, setup, variant, key=KEY)
    for name, path in g.bench.SEMANTICS.items():
        files = {"main.tex": path.read_bytes()}
        ref = None
        for arm in SETTINGS:
            with tempfile.TemporaryDirectory(dir=work) as tmp:
                row = {}
                proof = common.delivered(setup, trees, variant, Path(tmp), {"entry": "main.tex"},
                                         files, arm, row, ref, key=KEY)
                if ref is None:
                    ref = proof
                need(data["semantics"].setdefault(name, row["evidence"]) == row["evidence"],
                     "Different semantic input or writes")
        print("Matched", name, flush=True)
    data["edits"] = edits(work, setup, trees, variant)
    return data


def study(args, work, setup, trees, variant, data, save):
    live = work/"current"
    records = data["projects"] = []
    for extra in (False, True):
        for i, (project, versions) in enumerate(probe.projects(args)):
            key = project["id"]
            revisions = list(map(g.corpus.revision, versions))
            need((key, revisions) == check.PLAN[i], "Manuscript changed")
            if extra:
                item = records[i]
                if "stop" in item:
                    continue
                controls = item["extra"] = {}
            else:
                item = controls = dict(id=key, revisions=revisions, blocks=[], checks={})
                records.append(item)
            refs = probe.references(setup, trees, live, project, versions, controls)
            save()
            if not refs:
                continue
            for order in check.orders(i, extra):
                block = []
                item["blocks"].append(block)
                for arm in order:
                    sequence = [arm]
                    block.append(sequence)
                    for phase, files in zip(check.PHASES, [versions[0], *versions]):
                        ref = refs[-1] if phase == "edit" else refs[0]
                        row = {}
                        common.delivered(setup, trees, variant, live, project, files, arm, row, ref, key=KEY)
                        need(item["checks"].setdefault(phase, row["evidence"]) == row["evidence"],
                             "Different passes, delivery or read/write order")
                        result = check.prior.compact(row)
                        for stats, sample in zip(result[2:], row["samples"]):
                            stats.append(sample["cpu_us"])
                        sequence.append(result)
                        print(key, len(item["blocks"]), arm, phase, row["bytes"],
                              row["passes"], round(row["ns"]/1e6), flush=True)
                    probe.reset(live)
                save()
        if extra:
            break
        decision = check.screen({p["id"]: check.decode_blocks(p) for p in records if p["blocks"]})
        print("Screen", decision, flush=True)
        if not decision["extend"]:
            break


def verify(args, variant):
    stamp = json.loads((variant/"variant.json").read_text())
    need(all(g.sha(variant/k) == stamp[k] for k in ("candidate", "audit", "asan"))
         and stamp["builder"] == g.sha(Path(build.__file__))
         and stamp["patch"] == g.sha(g.corpus.ROOT/build.PATCH), "Different candidate")
    return stamp


def run(args):
    variant = args.variant.resolve()
    census = json.loads((args.census/"observations.json").read_text())
    need(check.census(census)["eligible"], "Failed census gate")
    stamp = verify(args, variant)
    if args.controls:
        gate = json.loads((args.controls/"report.json").read_text())
        check.controls(census, gate)
        need(gate["variant"] == stamp, "Different binaries")
    output = build.native.destination(args.output)
    data = dict(variant=stamp, indexes=census["indexes"], finished=False)
    def save():
        (output/"report.json").write_text(json.dumps(data))
    try:
        with probe.lab(args, output) as (work, setup, trees):
            need(KEY not in trees.arms["B"] and trees.indexes == data["indexes"]
                 and stamp["reference"] == g.sha(setup["stock"]) and stamp["format"] == setup["format"],
                 "Environment or stock changed")
            if not args.controls:
                data.update(controls(work, setup, trees, variant, census, args))
            else:
                study(args, work, setup, trees, variant, data, save)
            need(stamp == verify(args, variant), "Variant changed")
        data["finished"] = True
    finally:
        save()


if __name__ == "__main__":
    parser = probe.arguments()
    parser.add_argument("--variant", type=Path, required=True)
    parser.add_argument("--census", type=Path, required=True)
    parser.add_argument("--controls", type=Path)
    run(parser.parse_args())
