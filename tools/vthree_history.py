#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Replay each old and independent edit, including the rejected first builds."""
import argparse
import json
import sys
import re
from xml.etree.ElementTree import ParseError
from pathlib import Path
from itertools import chain
import subprocess
from hashlib import sha256

if __package__:
    from . import preview_trials as old, verify_vthree as control, verify_checkpoint as check
else:
    import preview_trials as old
    import verify_vthree as control
    import verify_checkpoint as check

held, v, build, need = old.held, control.v, control.build, control.need
BINARY = "52387ef6e19999169dc76b1305380dd1a35617e2cc54c167d216b436f9fa503c"
FLAGS = dict(control.study.bench.BULK, NOVATEX_V3="run")
save = control.study.f.study.save
BASE = held.source.DATA/"round31"
PANEL = "5f07dc5711914f8a40e467f1779ba0260358d7f684e3298abe70b0845731d201"
SELECTION = "99dc8a20e751a7ae884b2525e763d591d252ca0aa30747be007c4bf79f8a5f9e"
FROZEN = "31fd31a6c885fef3786916b54248ed152ab0dafa20182cde3dabdf41d1e3340d"
DETAILS = {"contraction": "bbox:88:88", "tensile": "bbox:68:88",
           "beamerexample-seminar": "font:TU/lmss/m/sc:6", "sample-bxjaprnind": "class:jsarticle:14:pLaTeX2e"}


def rejection(exc, live, entry):
    if isinstance(exc, ParseError):
        return "bbox:%d:%d" % exc.position
    text = (live/(Path(entry).stem+".log")).read_text(errors="replace")
    compact = "".join(text.split())
    if "LaTeXFontWarning:Fontshape\x60TU/lmss/m/sc'insize<6>notavailable" in compact:
        return "font:TU/lmss/m/sc:6"
    if "jsarticle.cls:14:LaTeXError:Thisfileneedsformat\x60pLaTeX2e'" in compact:
        return "class:jsarticle:14:pLaTeX2e"
    raise ValueError("Missing specific rejection witness")


def new_projects():
    data = (BASE/"manuscripts.txt").read_bytes().replace(b"\r\n", b"\n")
    need(sha256(data).hexdigest() == PANEL, "Changed preselection")
    seen = set()
    for project in data.decode().split("%% project ")[1:]:
        name, text = project.split("\n", 1)
        need(name not in seen and re.fullmatch("[a-z-]+", name), "Duplicate or unsafe selection")
        seen.add(name)
        history = []
        for step in range(4):
            edits = iter(range(3))
            def select(match):
                return match[2] if next(edits) < step else match[1]
            body, n = re.subn(r"\[\[([^|\n]+)\|(.+?)\]\]", select, text)
            need(n == 3, "Wrong edit count")
            files = {}
            for part in ("main.tex\n"+body).split("%% file "):
                member, contents = part.split("\n", 1)
                need(re.fullmatch(r"[\w-]+\.(?:tex|c)", member) and member not in files, "Bad member")
                files[member] = contents.encode()
            history.append(("first" if not step else "revision-"+str(step), files))
        need(len({v.g.corpus.revision(f) for _, f in history}) == 4, "Repeated revision")
        yield name, "original31", "main.tex", history, None, None
    need(len(seen) == 23, "Changed panel")


def screen(args):
    out = args.output.resolve()
    out.mkdir(exist_ok=args.resume)
    with v.lab.lab(args, out) as (work, setup, trees):
        live = work/"current"
        for key, _, entry, steps, _, _ in new_projects():
            path = out/(key+".json")
            if args.resume and path.exists():
                continue
            files = steps[0][1]
            try:
                _, row = v.measure(setup, trees, live, entry, files)
                record = [row[k] for k in ("revision", "pages", "passes", "visual")]
            except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired, ParseError) as exc:
                why = "invalid-pdf-bbox-xml" if isinstance(exc, ParseError) else check.diagnosis(exc, live, "main")
                record = [v.g.corpus.revision(files), 0, why]
                (out/(key+".reason")).write_text(str(exc))
                if (live/"main.log").exists():
                    (out/(key+".log")).write_bytes((live/"main.log").read_bytes())
            save(path, record)
            print(key, record[1:3], flush=True)
            if live.exists():
                v.lab.reset(live)


def inputs(args):
    previous = held.source.read(held.BASE/"audit.json", old.AUDIT)
    stock = held.source.read(held.BASE/"stock.json", held.STOCK)
    selections = held.source.read(held.BASE/"selection.json", held.SELECTION)
    extra = held.source.read(held.BASE/"edits.json", held.EDITS)
    known = previous["cases"] | previous["independent"]
    for key, kind, entry, _, history in held.audit.versions(args):
        case = known[key]
        yield key, kind, entry, history, case["failed"], case
    for key, spec in selections.items():
        if stock[key][0]:
            yield key, "independent29", spec["staged"], held.trajectory(spec, extra[key], args), None, known[key]
        else:
            files = held.audit.holdouts25.material(args, spec)
            yield key, "independent29", spec["staged"], [("first", files)], stock[key][1], None


def selected():
    table = held.source.read(BASE/"selection.json", SELECTION)
    panel = list(new_projects())
    need([s[0] for s in panel] == list(table), "Changed selection")
    for key, group, entry, edits, _, _ in panel:
        record = table[key]
        need(v.g.corpus.revision(edits[0][1]) == record[0], "Panel changed after screening")
        yield key, group, entry, edits, None if record[1] else record[2], None


def execute(cmd, folder, env, stem, files):
    sample, raw, end = v.study.execute(cmd, folder, env | FLAGS, stem)
    need(not any(tag in raw for tag in (b"NVSTORE ", b"NVPLAN ", b"NVRUN ", b"NovaTeX ")),
         "Probe or unexpected fallback")
    return sample, raw, end


def replay(spec, work, setup, trees, binary):
    key, kind, entry, history, failure, prior = spec
    live = work/"current"
    clean, refs, rows = [], [], []
    result = dict(key=key, group=kind, failed=failure, rows=rows)
    for arm in ("clean", "retained", "run"):
        config = dict(setup, exact=True)
        if arm == "run":
            config.update(stock=binary, executor=execute)
        for i, (label, files) in enumerate(history):
            ref = refs[i] if arm == "run" and not failure else None
            try:
                proof, row = v.measure(config, trees, live, entry, files, ref=ref)
            except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired, ParseError) as exc:
                if not failure:
                    raise
                why = ("invalid-pdf-bbox-xml" if isinstance(exc, ParseError)
                       else check.diagnosis(exc, live, Path(entry).stem))
                need(i == 0 and why == failure, "Different rejection "+key+" "+why)
                rows.append([arm, label, v.g.corpus.revision(files), why])
                if key in DETAILS:
                    detail = rejection(exc, live, entry)
                    need(detail == DETAILS[key], "Different underlying error")
                    result.setdefault("locations", []).append(detail)
                break
            need(not failure, "Unexpected recovery "+key)
            if prior:
                need([label, row["revision"], row["pages"]] == prior["audit"][i][:3] and
                     row["visual"] == prior["controls"][i][1][4], "Changed revision or rendering "+key)
            record = [label, row["revision"], row["pages"], row["visual"]]
            sample = [row["pdf_sha256"], row["evidence"], row["passes"], row["ns"],
                      max(s["rss"] for s in row["samples"])]
            if arm == "clean":
                clean.append(proof)
                rows.append([*record, sample])
                v.lab.reset(live)
            else:
                need(rows[i][:4] == record, "Different history")
                if arm == "retained":
                    check.controls.dep.compare_clean(clean[i], proof)
                    need(clean[i][0]["generated"] == proof[0]["generated"], "Changed generated files")
                    refs.append(proof)
                else:
                    need(row["bytes"] == "identical" and sample[:3] == rows[i][5][:3],
                         "Changed same-history PDF, pass count or IO "+key)
                rows[i].append(sample)
        if live.exists():
            v.lab.reset(live)
    if not failure:
        need(len(rows) == len(history) == len(refs) and len({r[3] for r in rows}) > 1, "Invisible history")
    return result


def run(args):
    twins, root, out = args.twins.resolve(), args.checkpoint.resolve(), args.output.resolve()
    info = build.kernel.verify(twins, root, build)
    need(not info["audit"] and info["binary"] == BINARY and 0 <= args.shard < args.count, "Bad build or shard")
    previous = held.source.read(held.BASE/"audit.json", old.AUDIT)
    out.mkdir(exist_ok=True)
    with v.lab.lab(args, out) as (work, setup, trees):
        need(previous["format"] == setup["format"] and list(trees.indexes) == previous["trees"] and
             build.kernel.native.sha(setup["stock"]) == info["erased"], "Different lab")
        specs = chain(inputs(args), selected()) if args.details else (selected() if args.panel else inputs(args))
        for i, spec in enumerate(specs):
            key = spec[0]
            if args.details and key not in DETAILS:
                continue
            if i % args.count != args.shard or (args.only and key not in args.only):
                continue
            target = out/(key+".json")
            if target.exists():
                need(args.resume, "Use a new output directory")
                validate(json.loads(target.read_bytes()), spec, info)
                continue
            print("start", i, key, flush=True)
            data = replay(spec, work, setup, trees, root/"checkpoint")
            data.update(binary=info["binary"], reference=info["erased"], format=setup["format"], trees=trees.indexes)
            validate(data, spec, info)
            save(target, data)
            print("ok", i, key, data["failed"] or len(data["rows"]), flush=True)
    need(info == build.kernel.verify(twins, root, build), "Build drift")


def validate(data, spec, info):
    key, kind, _, history, failure, prior = spec
    need((data["key"], data["group"], data["failed"]) == (key, kind, failure) and
         data["binary"] == info["binary"] and data["reference"] == info["erased"], "Unbound replay")
    rows = data["rows"]
    if failure:
        need(rows == [[arm, history[0][0], v.g.corpus.revision(history[0][1]), failure]
                      for arm in ("clean", "retained", "run")], "Missing rejection")
        if key in DETAILS:
            need(data.get("locations") == [DETAILS[key]]*3, "Lost error location")
        return
    if kind == "original31":
        screen_row = held.source.read(BASE/"selection.json", SELECTION)[key]
        need(len(rows) == 4 and len({r[3] for r in rows}) == 4 and
             [rows[0][1], rows[0][2], rows[0][4][2], rows[0][3]] == screen_row,
             "Changed stock or invisible panel edits")
    for i, (r, (label, files)) in enumerate(zip(rows, history, strict=True)):
        need(len(r) == 7 and r[:2] == [label, v.g.corpus.revision(files)] and r[2] > 0 and
             all(len(s) == 5 and min(s[2:]) > 0 and len(s[0]) == len(s[1]) == 64 for s in r[4:]) and
             r[5][:3] == r[6][:3], "Changed delivery")
        if prior:
            need(r[:3] == prior["audit"][i][:3] and r[3] == prior["controls"][i][1][4], "Old panel drift")


def schedule():
    """Join old manifests without requiring their third-party inputs for review."""
    old_data = held.source.read(held.BASE/"audit.json", old.AUDIT)
    for key, case in old_data["cases"].items():
        yield key, case["group"], case["failed"], case
    rejected = held.source.read(held.BASE/"stock.json", held.STOCK)
    for key, item in held.source.read(held.BASE/"selection.json", held.SELECTION).items():
        if rejected[key][0]:
            yield key, "independent29", None, old_data["independent"][key]
        else:
            members = sorted(item["members"].items())
            revision = sha256(json.dumps(members, separators=(",", ":")).encode()).hexdigest()
            yield key, "independent29", rejected[key][1], {"audit": [["first", revision]]}
    for spec in selected():
        yield spec[0], spec[1], spec[4], spec


def review(data):
    items = list(schedule())
    need(list(data) == [s[0] for s in items], "Lost project or changed order")
    previous = held.source.read(held.BASE/"audit.json", old.AUDIT)
    info = dict(binary=BINARY, erased=json.loads((BASE/"ordinary.json").read_bytes())["reference"])
    builds = dict(binary=info["binary"], reference=info["erased"],
                  format=previous["format"], trees=previous["trees"])
    totals = dict(accepted=0, rejected=0, revisions=0, passes=[0, 0, 0], byte_matches=0)
    for key, group, reason, spec in items:
        record = data[key]
        need(all(record[k] == val for k, val in builds.items()) and
             (record["key"], record["group"], record["failed"]) == (key, group, reason),
             "Different replay identity")
        rows = record["rows"]
        if group == "original31":
            validate(record, spec, info)
        elif reason:
            need(rows == [[arm, *spec["audit"][0][:2], reason] for arm in ("clean", "retained", "run")],
                 "Changed rejection")
        else:
            for row, expected, proof in zip(rows, spec["audit"], spec["controls"], strict=True):
                need(row[:3] == expected[:3] and row[3] == proof[1][4] and
                     [row[4][2], row[5][2]] == [len(c[2]) for c in proof[1:]], "Different stock trajectory")
        if reason:
            if key in DETAILS:
                need(record.get("locations") == [DETAILS[key]]*3, "Different error location")
            totals["rejected"] += 1
            continue
        totals["accepted"] += 1
        totals["revisions"] += len(rows)
        for row in rows:
            need(len(row) == 7 and row[5][:3] == row[6][:3] and re.fullmatch("[0-9a-f]{64}", row[3]),
                 "Candidate has different PDF, IO or convergence")
            for i, sample in enumerate(row[4:]):
                need(len(sample) == 5 and all(re.fullmatch("[0-9a-f]{64}", x) for x in sample[:2]) and
                     all(type(x) is int and x > 0 for x in sample[2:]), "Invalid process receipt")
                totals["passes"][i] += sample[2]
            totals["byte_matches"] += row[4][0] == row[5][0]
    return totals


def summarize():
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--details", type=Path)
    parser.add_argument("--trial", action="store_true")
    args = parser.parse_args(sys.argv[2:])
    if args.source:
        need(args.trial and not args.path.exists(), "Use a new trial destination")
        keys = [s[0] for s in schedule()]
        need(sorted(keys) == sorted(p.stem for p in args.source.glob("*.json")), "Unexpected shard set")
        data = {key: json.loads((args.source/(key+".json")).read_bytes()) for key in keys}
        if args.details:
            for key in DETAILS:
                other = json.loads((args.details/(key+".json")).read_bytes())
                need(all(other[k] == v for k, v in data[key].items()), "Changed rejection on recheck")
                data[key] = other
        review(data)
        save(args.path, data)
    data = json.loads(args.path.read_bytes()) if args.trial else held.source.read(args.path, FROZEN)
    print(json.dumps(review(data)))


if __name__ == "__main__":
    if sys.argv[1:2] == ["review"]:
        summarize()
        sys.exit(0)
    p = v.lab.arguments()
    for key in ("guides", "pictures", "ams", "manuals", "checkpoint"):
        p.add_argument("--"+key, type=Path, required=True)
    p.add_argument("--screen", action="store_true")
    p.add_argument("--panel", action="store_true")
    p.add_argument("--details", action="store_true")
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--shard", type=int, default=0)
    p.add_argument("--only", nargs="+")
    p.add_argument("--resume", action="store_true")
    args = p.parse_args()
    (screen if args.screen else run)(args)
