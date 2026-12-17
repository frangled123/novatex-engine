#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Serial, local diagnostics on the existing indexed corpus. Never use these times as gains."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

if __package__:
    from . import build_lpeg_span as build, review_texmf as study, check_fmt_restore as previous
else:
    import build_lpeg_span as build
    import review_texmf as study
    import check_fmt_restore as previous

g, tree, need = study.g, study.tree, study.need
PHASES = ("first", "unchanged", "edit")


class Indexed(tree.Trees):
    """Same B lookup slots and database coverage, with less temporary storage."""
    def __init__(self, env, work):
        self.work = work
        self.original = tree.roots(env["TEXMFHOME"])
        self.catalog = tree.manifest(self.original)
        self.mirrors = tuple(work/name for name in ("plain/texmf", "tree/usr/share/texlive/texmf-dist",
                                                     "tree/usr/share/texmf"))
        self.bundle = work/"unused"

        def materialize(src, dst):
            if os.stat(src).st_size > 65536:
                os.symlink(src, dst)
            else:
                shutil.copyfile(src, dst)

        for src, dst in zip(self.original, self.mirrors):
            shutil.copytree(src, dst, symlinks=True, copy_function=materialize)
            tree.freeze(dst)
        self.verify(False)
        need(tree.index(self.mirrors, work, env)[1] == 220892, "Changed index size")
        self.indexes = [g.sha(d/"ls-R") for d in self.mirrors]
        self.arms = tree.configure(env, work, self.mirrors, self.bundle)
        need(study.layout(self)["B"] == [111, 77], "Changed indexed paths")

    def verify(self, indexed):
        seen = set()
        for i, root in enumerate(self.mirrors):
            for path in root.rglob("*"):
                name = path.relative_to(root)
                if indexed and str(name) == "ls-R":
                    continue
                key = f"{i}/{name}"
                tag = self.catalog[key]
                seen.add(key)
                if tag[0] == "file":
                    if path.is_symlink():
                        need(path.readlink() == self.original[i]/name, "Wrong large-file link")
                    need(path.is_file() and g.sha(path) == tag[2], "Different distribution bytes")
                elif tag[0] == "missing":
                    need(os.readlink(path) == tag[1] and not path.exists(), "Changed missing link")
                else:
                    need(path.is_dir() and not path.is_symlink(), "Different directory")
        need(seen == self.catalog.keys(), "Different distribution inventory")

    def finish(self):
        tree.manifest(self.original)
        self.verify(True)
        need(self.indexes == [g.sha(d/"ls-R") for d in self.mirrors], "Indexes changed")


@contextmanager
def lab(args, output):
    need(sys.platform == "linux" and os.getuid() != 0, "Use a non-root Linux workspace")
    old = g.bench.ENV.copy()
    try:
        with tempfile.TemporaryDirectory(dir=output) as tmp:
            work = Path(tmp)
            env, setup = study.runtime(args, work)
            trees = Indexed(env, work)
            g.bench.ENV.clear()
            g.bench.ENV.update(trees.arms["B"])
            yield work, setup, trees
            trees.finish()
    finally:
        g.bench.ENV.clear()
        g.bench.ENV.update(old)


def projects(args):
    for project in g.corpus.register()["projects"]:
        yield project, [files for _, files in g.corpus.histories(project, args.docs, args.dist)[:2]]
    long = {"main.tex": (g.corpus.ROOT/"benchmarks/workloads/long.tex").read_bytes()}
    need(g.corpus.revision(long) == previous.LONG, "Long control changed")
    yield {"id": "long", "entry": "main.tex"}, [long]


def classify(function, location):
    # Lines in the pinned, unmodified source. Only charge sampled leaf PCs.
    if function == "luaV_execute":
        return 6
    if "/luapeg/lpeg.c:" not in location:
        return 7
    line = int(location.rsplit(":", 1)[1].split()[0])
    if 489 <= line <= 495:
        return 0
    if 540 <= line <= 557:
        return 1
    if 558 <= line <= 626 or 1645 <= line < 2182:
        return 2
    if 402 <= line < 540:
        return 3
    if 631 <= line < 1645 or 3281 <= line <= 3285:
        return 4
    return 5


def decode(binary, raw):
    line, = [l for l in raw.splitlines() if l.startswith(b"NV17 ")]
    _, name, *values = line.split()
    if name == b"counts":
        need(binary.name == "count" and len(values) == 25, "Wrong census")
        return list(map(int, values))
    need(binary.name == "sample" and name == b"pc", "Wrong sampler")
    cpu, n, *pcs = values
    need(len(pcs) == int(n) > 0, "Missing CPU samples")
    lines = subprocess.check_output(["addr2line", "-f", "-e", binary], input=b"\n".join(pcs)+b"\n",
                                    timeout=30).decode().splitlines()
    need(len(lines) == 2*len(pcs), "Missing symbol")
    bins = [0]*8
    for function, location in zip(lines[::2], lines[1::2]):
        bins[classify(function, location)] += 1
    return [int(cpu), *bins]


def reset(live):
    # Keep a single path for file identifiers and the recorder.
    with tempfile.TemporaryDirectory(dir=live.parent) as tmp:
        live.rename(Path(tmp)/"done")


def references(setup, trees, live, project, versions, data):
    refs = []
    data["refs"] = []
    for files in versions:
        row = dict(mode="B", write_order=[])
        try:
            ref = study.trial(setup, trees, live, project, files, row)
        except RuntimeError as exc:
            if (project["id"] != "xiaoshan" or refs or "Overfull \\vbox" not in str(exc)
                    or not str(exc).endswith("at line 13")):
                raise
            data["stop"] = ["overfull-vbox-line-13", row["ns"], row["passes"]]
            print(project["id"], "stock", data["stop"], flush=True)
            reset(live)
            return []
        refs.append(ref)
        data["refs"].append([row["ns"], row["passes"], row["pages"]])
        reset(live)
    if len(refs) == 2:
        need(refs[0][0]["pages"] != refs[1][0]["pages"], "Unchanged edit")
    return refs


def observe(args):
    root = args.diagnostic.resolve()
    stamp = json.loads((root/"build.json").read_text())
    need(all(g.sha(root/k) == stamp[k] for k in ("sample", "count"))
         and stamp["observer"] == g.sha(g.corpus.ROOT/build.OBSERVER), "Diagnostics changed")
    output = build.native.destination(args.output)
    data = dict(build=stamp, plan=g.corpus.PIN, tree=tree.TREE, projects=[], finished=False)
    try:
        with lab(args, output) as (work, setup, trees):
            need(g.sha(setup["stock"]) == stamp["reference"] and setup["format"] == stamp["format"],
                 "Different baseline")
            data["indexes"] = trees.indexes
            live = work/"current"
            for project, versions in projects(args):
                key = project["id"]
                item = dict(id=key, revisions=list(map(g.corpus.revision, versions)))
                data["projects"].append(item)
                refs = references(setup, trees, live, project, versions, item)
                if not refs:
                    continue
                checks = item["checks"] = {}
                for kind in ("count", "sample"):
                    binary = root/kind
                    config = dict(setup, decode=lambda raw, inputs: decode(binary, raw))
                    item[kind] = []
                    for phase, files in zip(PHASES, [versions[0], *versions]):
                        ref = refs[-1] if phase == "edit" else refs[0]
                        row = dict(mode="B", write_order=[])
                        study.trial(config, trees, live, project, files, row, ref, (binary, {}))
                        proof = previous.evidence(row)
                        need(checks.setdefault(phase, proof) == proof and row["write_order"] and
                             len(row["samples"]) == row["passes"], "Different passes or order")
                        item[kind].append([row["bytes"], *[s["trace"] for s in row["samples"]]])
                        print(key, kind, phase, row["bytes"], row["passes"], row["samples"][0]["trace"],
                              flush=True)
                    reset(live)
        data["finished"] = True
    finally:
        (output/"observations.json").write_text(json.dumps(data))


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("twins", "probe", "docs", "dist", "output"):
        parser.add_argument("--"+key, type=Path, required=True)
    return parser


if __name__ == "__main__":
    parser = arguments()
    parser.add_argument("--diagnostic", type=Path, required=True)
    observe(parser.parse_args())
