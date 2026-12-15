#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise repeated edits, invalidation and new sessions on trusted source maps."""

import argparse
from pathlib import Path
import re

if __package__:
    from . import rolling as r, check_folios, bench_experiment
else:
    import rolling as r
    import check_folios
    import bench_experiment

c = r.c
require = c.require
EFFECT = br'\directlua{local f=assert(io.open("main.events","w")) f:write("Tray weighed") f:close()}'


def revisions(case, runs):
    if case == "runoff":
        seed = r.ledger()
        yield "seed", seed
        body = seed["body.tex"].replace(b"12 grams", b"18 grams")
        yield "reading", {**seed, "body.tex": body}
        moved = body.replace(br"\section", b"\\clearpage\n\\section")
        yield "insert", {**seed, "body.tex": moved}
        yield "after-insert", {**seed, "body.tex": moved.replace(b"18 grams", b"21 grams")}
        yield "undo", seed
        yield "after-undo", {**seed, "body.tex": body}
        yield "write", {**seed, "body.tex": body + EFFECT + b"\n"}
        return
    seed = check_folios.source(case == "math")
    yield "seed", seed
    if case == "math":
        for i in range(runs):
            yield f"tail-{i+1}", {**seed, "closing.tex": f"回到桥下再测一次。结果是 $x={101+i}$。\n".encode()}
        return
    first, _, swap = check_folios.edits(seed, False)
    yield first
    yield swap
    yield "new-leaf", {**swap[1], "entry.tex": b"Next we measured $v=7t$.\n"}
    yield "undo", seed
    yield "after-undo", first[1]


def destinations(row, target):
    links = row["pages"][0]["links"]
    back = row["pages"][-1]["links"]
    bookmarks = row["bookmarks"]
    require([(b["title"], b["target"]["page"]) for b in bookmarks] ==
            [("Guide", 1), ("Scale reading", target)] and
            [a["target"] for a in links] == [bookmarks[-1]["target"]] and
            [a["target"] for a in back] == [bookmarks[0]["target"]], "Wrong bookmark or link")


def validate(files, folder, row):
    body = files["body.tex"]
    target = 22 if br"\clearpage" in body else 21
    require(len(row["pages"]) == target, "Wrong page count")
    destinations(row, target)
    aux = (folder / "main.aux").read_bytes()
    toc = (folder / "main.toc").read_bytes()
    end = b"{" + str(target).encode() + b"}"
    require(aux.count(br"\newlabel{sample}") == 1 and br"\newlabel{sample}{{2.1}" + end in aux
            and br"\gdef \@abspage@last" + end in aux and toc.count(b"Scale reading") == 1
            and b"{2.1}Scale reading}" + end in toc, "Stale references or contents")
    text = c.bench.run(["pdftotext", "main.pdf", "-"], folder).decode().split("\f")
    first = " ".join(text[0].split())
    match = re.search(rb"contained ([0-9]+ grams\.)", body)
    require(re.search(r"2\.1 Scale reading[. ·]+" + str(target) + r"\b", first) and
            f"sample is on page {target}." in first and match and
            match[1].decode() in " ".join(text[target-1].split()), "Stale printed page or reading")
    require(row.get("events") == ("Tray weighed" if EFFECT in body else None), "Wrong receipt")


def verify(case, edits, enabled):
    retired = {"insert": "rerun-required", "undo": "rerun-required" if case == "runoff"
               else "input-order-changed", "reorder": "input-order-changed", "write": "prefix-or-effects"}
    parent = None
    for index, entry in enumerate(edits):
        label = entry["step"]
        row = entry["builds"]["session"]
        reason = (retired.get(label) if enabled else "disabled") if index else None
        expected = "first" if not index else ("fallback" if reason else "hit")
        require(row["decision"] == expected and row.get("reason") == reason, f"Unexpected result {label}")
        if parent:
            require((row["epoch"], row["prepared_from"]) == parent, "Old parent used")
        if expected == "hit":
            require(parent and "prepare" not in entry and entry["changed"], "Unprepared replay")
            if case == "runoff":
                require(row["pages"][:20] == basis[:20] and row["pages"][20:] != basis[20:],
                        "Stale chapter or changed prefix")
            continue
        previous, parent = parent, None
        if enabled and label != "write":
            setup = entry["prepare"]
            require(setup["decision"] == "ready" and setup["revision"] == entry["revision"] and
                    (not previous or setup["epoch"] > previous[0]), "Stale setup")
            parent = (setup["epoch"], setup["revision"])
            basis = row["pages"]
        else:
            require("prepare" not in entry, "Unexpected preparation")
        if label == "undo":
            require(entry["revision"] == edits[0]["revision"] and
                    row["pages"] == edits[0]["builds"]["session"]["pages"], "Undo mismatch")


def faults(root, paths, pub, report):
    last = report["edits"][-1]
    winner = c.native.sha(pub.pdf)
    seed = check_folios.source(False)
    old = pub.begin(seed)
    newest = pub.begin(seed)
    for req in (old, newest):
        if req is newest:
            pub.cancel(req)
        try:
            pub.commit(req, last, root)
        except c.publication.Refused as exc:
            require(str(exc) == "superseded", "Missed invalidated ticket")
        else:
            raise RuntimeError("Published a cancelled revision")
    broken = {**seed, "far-bank.tex": b"\\UnknownStation\n"}
    ticket = pub.begin(broken)
    for role in ("reference", "candidate"):
        try:
            c.full(paths, root / ("bad-" + role), broken, {}, candidate=role == "candidate")
        except RuntimeError as exc:
            require("far-bank.tex:1:" in str(exc) and "Undefined control sequence" in str(exc),
                    "Mislocated edit error")
        else:
            raise RuntimeError("Bad control accepted")
    pub.cancel(ticket)
    require(winner == c.native.sha(pub.pdf) == last["builds"]["session"]["pdf_sha256"], "Lost last PDF")
    report["controls"] = dict(diagnostic="far-bank.tex:1", preserved=winner, cancelled=True, superseded=True)


def stale_pass(work, row):
    # On this intentionally unpublishable pass the new .aux points at a real
    # page, yet the already shipped first page still displays the old target.
    aux = (work / "main.aux").read_bytes()
    new = re.search(rb"\\newlabel\{sample\}\{\{2\.1\}\{([0-9]+)\}", aux)
    first = c.bench.run(["pdftotext", "-f", "1", "-l", "1", "main.pdf", "-"], work)
    old = re.search(rb"sample is on page ([0-9]+)\.", b" ".join(first.split()))
    require(new and old and {new[1], old[1]} == {b"21", b"22"}, "Missing stale pass control")
    row["discarded"] = dict(printed=int(old[1]), aux=int(new[1]), pdf_sha256=c.native.sha(work / "main.pdf"))


def summarize(entries):
    hot = entries[1:]
    active = [e["builds"]["session"] for e in hot]
    hits = sum(b["decision"] == "hit" for b in active)
    result = dict(hits=hits, edits=len(hot), hit_rate=hits / len(hot),
                  fallbacks=[b["reason"] for b in active if b["decision"] == "fallback"],
                  passes={}, totals_ms={}, peak_kib={})
    parents = [e["prepare"] for e in entries if "prepare" in e]
    for role in r.ROLES:
        rows = [e["builds"][role] for e in entries]
        result["passes"][role] = sum(row["passes"] for row in rows)
        result["totals_ms"][role] = round(sum(row["total_ms"] for row in rows), 3)
        result["peak_kib"][role] = max((row["peak_rss_kib"] for row in rows
                                        if row.get("peak_rss_kib") is not None), default=None)
    result["passes"]["rejected"] = sum(b.get("rejected_passes", 0) for b in active)
    result["passes"]["prepare"] = sum(p["passes"] for p in parents)
    result["peak_kib"]["parent"] = max((p["start"]["parent_peak_rss_kib"] for p in parents), default=None)
    result["peak_kib"]["manager"] = max((p["start"]["manager_peak_rss_kib"] for p in parents), default=None)
    result["skipped_shipouts"] = sum(next(p["start"].get("prefix_pages", 0)
        for p in parents if p["epoch"] == b["epoch"]) for b in active if b["decision"] == "hit")
    for key in ("ready_ms", "verified_ms", "checked_ms", "total_ms"):
        data = {role: [dict(ms=e["builds"][role][key]) for e in hot] for role in r.ROLES}
        summary = result[key] = {role: c.bench.summary(data[role]) for role in r.ROLES}
        for role in ("retained", "off", "clean"):
            summary[role + "_over_session"] = bench_experiment.ratio(list(zip(data[role], data["session"])))
    for key in ("wall_until_publish_ms", "wall_total_ms"):
        result[key] = c.bench.summary([dict(ms=e[key]) for e in hot])
        result["totals_ms"][key] = round(sum(e[key] for e in entries), 3)
    return result


def run(args):
    twins, session = args.twins.resolve(), args.session.resolve()
    paths, build, variant = c.session.engines(twins, session)
    root = c.native.destination(args.output)
    manager, compiler = c.session.build_manager(root) if args.reuse else (None, None)
    for case in (("tree", "runoff", "math") if args.case == "all" else (args.case,)):
        report = c.bench.report_header(paths, 120, "rolling")
        report.update(checked=False, edits=[], manifests={}, build=build, experiment=variant,
                      manager=compiler, reuse=args.reuse, case=case)
        try:
            history = case == "runoff"
            pub = r.trace(root / case, paths, manager, report, revisions(case, args.runs),
                          history=history, validate=validate if history else None,
                          discarded=stale_pass if history else None)
            verify(case, report["edits"], args.reuse)
            if case == "tree":
                faults(root, paths, pub, report)
            require(c.session.engines(twins, session)[1:] == (build, variant), "Changed toolchain")
            summary = report["summary"] = summarize(report["edits"])
            print("Verified rolling", case, summary["hits"], "of", summary["edits"],
                  summary["passes"], summary["totals_ms"], flush=True)
            report["checked"] = True
        finally:
            c.bench.save_report(report, root / (case + ".json"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--twins", type=Path, default=Path("out/twins"))
    parser.add_argument("--session", type=Path, default=Path("out/session"))
    parser.add_argument("--reuse", action="store_true", help="Enable the Linux parent experiment")
    parser.add_argument("--case", choices=("tree", "runoff", "math", "all"), default="all")
    parser.add_argument("--runs", type=int, default=2, help="Number of consecutive math tail edits")
    args = parser.parse_args()
    if not 1 <= args.runs <= 500:
        parser.error("Use 1..500 math edits")
    run(args)
