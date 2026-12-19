#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Additional controls for empty font caches and an actual external backend."""

from datetime import datetime
import gzip
import hashlib
import json
from pathlib import Path
import re
import tempfile

if __package__:
    from . import v2_benchmark as timing
else:
    import v2_benchmark as timing

v, g, host = timing.v, timing.g, timing.host
need, clock = timing.need, timing.clock


STAMP = re.compile(rb"\x04\x05meta\x04\x08created\x04\x14"
                   rb"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)"
                   rb"\x04\x08formats\x04\x09modified\x04\x0bstatistics")


def generated_stamp(payload):
    """Recognize one pooled wall-clock literal in *generated* Lua 5.3 metadata.

    Never execute the cache. Keep raw hashes and require every other byte of
    the decoded payload to match, including paths, font identities and code.
    """
    if not payload.startswith(b"\x1bLuaS"):
        return None
    found = list(STAMP.finditer(payload))
    if len(found) != 1:
        return None
    left, right = found[0].span(1)
    value = payload[left:right].decode("ascii")
    datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    stable = hashlib.sha256(payload[:left]+b"\x00"*19+payload[right:]).hexdigest()
    return dict(stable=stable, offset=left, length=len(payload), timestamp=value,
                payload=hashlib.sha256(payload).hexdigest())


class EmptyCache:
    """An initially empty directory. No installed or project file is eligible."""

    def __init__(self, trees, root):
        self.trees, self.arms, self.root = trees, trees.arms, root
        self.stamps = {}

    def identity(self, path, mode):
        key, original = self.trees.identity(path, mode)
        if (key[0] == "external" and path.is_relative_to(self.root) and
                path.resolve() == path and path.suffix == ".gz"):
            stamp = generated_stamp(gzip.decompress(path.read_bytes()))
            if stamp is not None:
                self.stamps[key[2]] = stamp
                key = (*key[:2], stamp["stable"])
        return key, original

    def record(self, folder, entry, row, *, retain=False):
        inputs = g.bench.measurements.tex_inputs(folder, jobname=Path(entry).stem, all_recorded=True)
        inventory = [f for f in inputs["files"] if f["scope"] != "project"]
        need(g.digest(inventory) == row["raw_resources"], "Raw resource drift")
        for f in inventory:
            if f["sha256"] in self.stamps:
                f["sha256"] = self.stamps[f["sha256"]]["stable"]
        # Both ordered inputs and the complete final inventory are checked.
        stable = g.digest(inventory)
        proof = v.common.check.evidence(dict(row, raw_resources=stable))
        if retain:
            row["inventory"] = stable
        return dict(proof=proof, raw_inventory=row["raw_resources"], stamps=self.stamps)


def clean(setup, trees, root, entry, files):
    folder = root/"input"
    row = dict(mode="B", write_order=[])
    ref = v.study.trial(setup, trees, folder, {"entry": entry}, files, row)
    orders = [s["order"] for s in row["samples"]]
    evidence = trees.record(folder, entry, row) if isinstance(trees, EmptyCache) else None
    v.lab.reset(folder)
    return ref, orders, evidence


def cold(work, setup, trees, engine, entry, files, key, index):
    """Same cache path for all arms, freshly created before every first pass."""
    env = trees.arms["B"]
    cache = work/"empty"
    live = work/"input"
    target = work/"published.pdf"
    data = dict(id=key, revision=g.corpus.revision(files), rows=[])
    try:
        warm, warm_order, _ = clean(setup, trees, work, entry, files)
        trees.arms["B"] = dict(env, TEXMFVAR=str(cache), TEXMFCACHE=str(cache), XDG_CACHE_HOME=str(cache))
        cache.mkdir()
        ref, cold_order, raw = clean(setup, EmptyCache(trees, cache), work, entry, files)
        g.check_warmup(warm, ref)
        data.update(warm=warm_order, cold=cold_order, reference=raw)
        v.lab.reset(cache)
        for block in (0, 1):
            order = ("stock", "ABCD") if (index+block) % 2 == 0 else ("ABCD", "stock")
            for arm in order:
                cache.mkdir()
                row = dict(mode="B", write_order=[])
                cfg = dict(setup, publication=lambda path: timing.publish(path, target))
                with v.v2_state.Session("ABCD") as session:
                    if arm == "ABCD":
                        cfg.update(stock=engine, session=session)
                    view = EmptyCache(trees, cache)
                    v.study.trial(cfg, view, live, {"entry": entry}, files, row, ref)
                    need(g.sha(target) == row["pdf_sha256"] and
                         [s["order"] for s in row["samples"]] == cold_order,
                         "Cold pass resource drift")
                    proof = view.record(live, entry, row)
                    need(raw["proof"] == proof["proof"], "Cold execution mismatch")
                    data["rows"].append(dict(key=key, block=block, arm=arm, outcome="ok", ns=row["ns"],
                                             **proof, bytes=row["bytes"], passes=row["passes"],
                                             rss=max(s["rss"] for s in row["samples"]),
                                             state=session.resident_bytes()))
                    print("cold", key, block, arm, row["bytes"], row["ns"], flush=True)
                v.lab.reset(live)
                v.lab.reset(cache)
        return data
    finally:
        trees.arms["B"] = env


def bibliography(work, setup, trees, engine):
    """Time the actual host with BibTeX, including the source and ownership checks."""
    fixtures = v.FIXTURES/"workloads"
    bib = (fixtures/"sources.bib").read_bytes()
    initial = {"main.tex": (fixtures/"bibliography.tex").read_bytes(), "sources.bib": bib}
    changed = dict(initial, **{"sources.bib": bib.replace(b"eastern marsh", b"western marsh")})
    need(initial != changed, "Missing edit")
    data = []
    controls = {}
    for block in (0, 1):
        arms = timing.plan.NATIVE
        for arm in (arms if not block else arms[::-1]):
            exe = setup["stock"] if arm == "stock" else engine
            modules = "" if arm in ("stock", "off") else arm
            with tempfile.TemporaryDirectory(dir=work) as folder:
                root, output = Path(folder)/"project", Path(folder)/"publication"
                g.stage(root, initial, False)
                start = clock()
                with host.Job(root, "main.tex", output, exe, trees.arms["B"], modules) as job:
                    prepare = clock()-start
                    rows = []
                    for phase, files in zip(timing.plan.PHASES, (initial, initial, changed)):
                        g.stage(root, files, False)
                        start = clock()
                        row = job.deliver(expected=g.corpus.revision(files))
                        elapsed = clock()-start
                        commands = [s["tool"] for s in row["records"]]
                        need(commands == timing.plan.BIBTEX[phase] and
                             not any(s.get("audit") for s in row["records"]),
                             f"Changed process policy {phase}: {commands}")
                        proof = g.bp.daily.check_pdf(job.target)
                        proof.pop("pdf_sha256")
                        aux = host.auxiliary(job.live)
                        need("main.bbl" in aux and row["sha256"] == g.sha(job.target) ==
                             g.sha(job.live/"main.pdf"), "Unverified bibliography output")
                        pages = g.digest(proof["pages"])
                        proof = g.digest([proof, aux])
                        if phase == "unchanged":
                            need(rows[0]["proof"] == proof and first_pdf == row["sha256"],
                                 "Stable bibliography changed")
                        elif phase == "first":
                            first_pdf = row["sha256"]
                            initial_bbl = aux["main.bbl"]
                            initial_pages = pages
                        else:
                            need(initial_bbl != aux["main.bbl"] and initial_pages != pages,
                                 "Invisible library edit")
                        need(controls.setdefault(phase, proof) == proof, "Bibliography mismatch")
                        rows.append(dict(arm=arm, block=block, phase=phase, ns=elapsed, state=row["state"],
                                         commands=commands, proof=proof, revision=row["revision"]))
                        print("bibtex", block, arm, phase, elapsed, commands, flush=True)
                    start = clock()
                data.append(dict(arm=arm, block=block, setup_ns=prepare, close_ns=clock()-start, rows=rows))
    need(controls["first"] != controls["edit"], "Edit had no effect")
    return data


def run(args):
    variant = args.variant.resolve()
    build = v.build_v2.verify(args.twins.resolve(), variant)
    need(not build["audit"], "Expected an ordinary build")
    engine = variant/"novatex-v2"
    output = v.build_v2.native.destination(args.output)
    data = dict(build=build, cold=[], finished=False)
    try:
        with v.lab.lab(args, output) as (work, setup, trees):
            need(build["inputs"]["reference"] == g.sha(setup["stock"]), "Wrong reference")
            for index, (key, _, entry, revisions) in enumerate(timing.v2_corpus.projects(args.docs, args.dist)):
                if index in (0, 4, 7, 14):
                    data["cold"].append(cold(work, setup, trees, engine, entry, revisions[0][1], key, index))
                    (output/"result.json").write_text(json.dumps(data))
            data["bibtex"] = bibliography(work, setup, trees, engine)
            need(build == v.build_v2.verify(args.twins.resolve(), variant), "Build changed")
        data["finished"] = True
    finally:
        (output/"result.json").write_text(json.dumps(data))


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.add_argument("--variant", type=Path, required=True)
    run(parser.parse_args())
