#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Trusted, in-memory, flat article projects. No arbitrary project discovery."""

from pathlib import Path
import platform
import re
import subprocess
import threading
import time

if __package__:
    from . import bench, bench_edits as edits, bench_session as replay, build_twins as native
    from . import check_twins, portable_session as once, publication, session
else:
    import bench
    import bench_edits as edits
    import bench_session as replay
    import build_twins as native
    import check_twins
    import portable_session as once
    import publication
    import session

require = check_twins.require
FILE = re.compile(r"[a-z][a-z0-9-]{0,47}\.(?:tex|sty|png)")
INPUT = re.compile(rb"\\input\{([a-z][a-z0-9-]{0,47}\.tex)\}")
MAIN = br"\documentclass{article}" + b"\n"
CJK = br"""\documentclass[UTF8,fontset=fandol]{ctexart}
\usepackage{amsmath,unicode-math}
\setmathfont{XITSMath-Regular.otf}
"""
AMS = MAIN + b"\\usepackage{amsmath,amssymb}\n"
FORMULA = re.compile(r"\$([^$\r\n]+)\$|\\\[([^\[\]\r\n]+)\\\]")
MATH_COMMANDS = {"frac", "sqrt", "sum", "alpha", "beta", "gamma", "pi", "cdot", "leq", "geq", "infty"}
REF = re.compile(r"\\(?:label|pageref|ref)\{[a-z][a-z0-9:-]{0,39}\}|\\refstepcounter\{equation\}")
LABEL = re.compile(rb"\\newlabel\{([a-z][a-z0-9:-]{0,39})\}\{\{([0-9]*)\}\{[0-9]+\}\{\}"
                   rb"\{(?:equation\.([0-9]+))?\}\{\}\}")
START = br"""\begin{document}
\input{body.tex}
\end{document}
"""
CLOCK = time.perf_counter_ns


def check_files(files):
    require("main.tex" in files and "body.tex" in files and
            all(FILE.fullmatch(name) and isinstance(data, bytes) for name, data in files.items()),
            "Only flat trusted project files")


def formula(value):
    depth = 0
    if not value.strip():
        return False
    for token in re.findall(r"\\[a-zA-Z]+|.", value):
        if token == "{":
            depth += 1
            if depth > 12:
                return False
        elif token == "}":
            depth -= 1
            if depth < 0:
                return False
        elif token.startswith("\\"):
            if token[1:] not in MATH_COMMANDS:
                return False
        elif not (token.isascii() and (token.isalnum() or token in " +*/=(),.^_-")):
            return False
    return depth == 0


def leaf(data, chinese):
    try:
        value = data.decode("utf-8").replace("\r\n", "\n")
    except UnicodeError:
        return False
    if not value.strip() or "^^" in value or "$$" in value:
        return False
    prose = FORMULA.sub(lambda m: " " if formula(m[1] or m[2]) else "$", value)
    prose = REF.sub(" ", prose)
    extra = r"\u4e00-\u9fff，。！？、：；（）" if chinese else ""
    return bool(re.fullmatch(r"[a-zA-Z0-9 ,.!?:;\n" + extra + "-]+", prose))


def layout(files):
    """Return the actual input order and every structural input. No shared subtrees."""
    check_files(files)
    header = files["main.tex"]
    if (header not in (MAIN + START, MAIN + b"\\usepackage{amsmath}\n" + START, AMS + START, CJK + START)
            or len(files) > 34 or any(len(data) > 65536 for data in files.values())):
        return None
    names = []
    indexes = {}

    def walk(key, depth):
        if depth > 8:
            return False
        indexes[key] = files[key]
        count = len(names)
        for line in files[key].replace(b"\r\n", b"\n").removesuffix(b"\n").split(b"\n"):
            if line == br"\newpage":
                continue
            match = INPUT.fullmatch(line)
            if not match:
                return False
            name = match[1].decode()
            if name not in files or name in names or name in ("main.tex", "body.tex"):
                return False
            names.append(name)
            if not leaf(files[name], header == CJK + START) and not walk(name, depth + 1):
                return False
        return len(names) > count

    if walk("body.tex", 1) and set(files) == {"main.tex", "body.tex", *names}:
        return names, indexes
    return None


def graph(files):
    parsed = layout(files)
    return parsed[0] if parsed else None


def dependency_graph(files, folder):
    """Record structural edges and settled label consumers only inside the grammar."""
    parsed = layout(files)
    if not parsed:
        return None
    names, indexes = parsed
    inputs = {k: [n.decode() for n in INPUT.findall(data)] for k, data in indexes.items()}
    inputs["main.tex"] = ["body.tex"]
    labels, readers = {}, {}
    for name in names:
        if name in indexes:
            continue
        for command, raw in re.findall(rb"\\(label|ref|pageref)\{([^}]+)\}", files[name]):
            key = raw.decode("ascii")
            if command == b"label":
                require(key not in labels, "Ambiguous label")
                labels[key] = name
            else:
                readers.setdefault(key, []).append(dict(file=name, command=command.decode()))
    targets = {}
    for line in (folder / "main.aux").read_bytes().splitlines():
        if match := LABEL.fullmatch(line):
            targets[match[1].decode()] = bench.sha(line)
    if (set(targets) != set(labels) or not readers.keys() <= labels.keys() or
            [k for k in local_order(folder) if k in files] != ["main.tex", "body.tex", *names]):
        return None
    return dict(inputs=inputs, labels=labels, readers=readers, targets=targets)


def affected(before, after, changed):
    """Report semantic dependents, not a licence to reuse any of their pages."""
    if not before or not after:
        return None
    names = set(changed)
    for label in before["labels"].keys() | after["labels"].keys():
        if any(before[key].get(label) != after[key].get(label) for key in ("targets", "labels")):
            for tree in (before, after):
                names.update(item["file"] for item in tree["readers"].get(label, []))
    return sorted(names)


def decline(before, after):
    check_files(after)
    if set(before) != set(after):
        return "lookup-set-changed"
    if before["main.tex"] != after["main.tex"]:
        return "preamble-changed"
    if before["body.tex"] != after["body.tex"]:
        return "input-order-changed"
    a, b = layout(before), layout(after)
    if not a or not b:
        return "outside-grammar"
    if a != b:
        return "input-order-changed"
    return None


def local_order(folder):
    names = [s[6:].removeprefix("./") for s in (folder / "main.fls").read_text(errors="replace").splitlines()
             if s.startswith("INPUT ") and not Path(s[6:]).is_absolute()]
    return names


def trusted_seed(folder, files):
    names = graph(files)
    if not names or any((folder / k).read_bytes() != v for k, v in files.items()):
        return False
    if local_order(folder) != ["main.tex", "main.aux", "body.tex", *names, "main.aux"]:
        return False
    aux = (folder / "main.aux").read_bytes().replace(b"\r\n", b"\n")
    lines = aux.split(b"\n")
    if len(lines) < 3 or lines[-1] or lines[0].rstrip(b" ") != br"\relax" or not re.fullmatch(
            rb"\\gdef \\@abspage@last\{[0-9]+\}", lines[-2]):
        return False
    labels = set()
    for line in lines[1:-2]:
        match = LABEL.fullmatch(line)
        if not match or match[1] in labels or (match[3] and match[3] != match[2]):
            return False
        labels.add(match[1])
    return True


# Register at the actual LaTeX hook. main.tex, the index and prose are not rewritten.
GATE = (r"\AddToHook{begindocument/end}{\directlua{"
        r'io.write(string.char(10).."CHAPTER_READY"..string.char(10)) '
        r'io.flush() assert(io.read(4)=="next")}}\input{main.tex}')


def resume(engine, folder, seed, before, after, row, *, cancel=False):
    """Prepare the unmodified candidate, then admit exactly one checked revision."""
    start = CLOCK()
    reason = decline(before, after)
    if reason or not trusted_seed(seed, before):
        return reason or "seed-inputs"
    deps = once.dependencies(seed)
    files = {"main.tex": before["main.tex"], "main.aux": (seed / "main.aux").read_bytes()}
    replay.stage(folder, files)
    env = bench.ENV.copy()
    argv = engine if isinstance(engine, tuple) else (engine,)
    args = [*argv, "-interaction=nonstopmode", "-halt-on-error", "-file-line-error",
            "-no-shell-escape", "--nosocket", "-recorder", "-jobname=main", GATE]
    with subprocess.Popen(args, cwd=folder, env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as child:
        timer = threading.Timer(100, child.kill)
        timer.start()
        try:
            for line in child.stdout:
                if line.strip() == b"CHAPTER_READY":
                    break
            else:
                return "no-boundary"
            row.update(once.observe(child, argv, platform.machine()))
            row.update(prepare_ms=session.elapsed(start), dependencies=len(deps))
            if cancel:
                return "cancelled"
            if env != bench.ENV or any(not p.is_file() or native.sha(p) != h for p, h in deps.items()):
                return "context-changed"
            if ((folder / "main.tex").read_bytes() != before["main.tex"] or
                    any(p.is_symlink() or p.name not in ("main.tex", "main.aux", "main.fls", "main.log")
                        for p in folder.iterdir())):
                return "staged-files"
            begin = CLOCK()
            replay.stage(folder, {k: v for k, v in after.items() if k != "main.tex"})
            child.communicate(b"next", timeout=60)
            row["resume_ms"] = session.elapsed(begin)
            if child.returncode:
                return "child-error"
            log = (folder / "main.log").read_text(errors="replace")
            if (bench.REPEAT.search(log) or bench.BAD.search(log) or env != bench.ENV
                    or (folder / "main.aux").read_bytes() != files["main.aux"]):
                return "rerun-required"
            row.update(passes=1, aux=bench.auxiliary_state(folder), decision="one-use")
        finally:
            timer.cancel()
            if child.poll() is None:
                child.kill()
            row["exit"] = child.wait(timeout=10)
            row["ms"] = session.elapsed(start)
    return None


def sample(folder, sources, row, report, evidence):
    start = CLOCK()
    replay.inspect(folder, row, sources, report, evidence, validate=lambda *_: None)
    with bench.pdf_semantics.pymupdf.open(folder / "main.pdf") as pdf:
        row["glyphs"] = [bench.measurements.digest(bench.pdf_semantics.glyph_trace(p)) for p in pdf]
    row["local_order"] = local_order(folder)
    events = folder / "main.events"
    if events.is_file():
        row["events"] = events.read_bytes().decode("ascii")
    row.update(status="verified", verify_ms=session.elapsed(start))


def compare(entry, report, evidence):
    replay.compare(entry, report, evidence, "clean", ["retained", "session"])
    rows = entry["builds"]
    for name in ("retained", "session"):
        # Read counts for auxiliary files can differ on a fresh project.
        for row in (rows[name], rows["clean"]):
            row["project_order"] = [k for k in row["local_order"] if k in entry["source_sha256"]]
        require(rows[name]["glyphs"] == rows["clean"]["glyphs"] and
                rows[name]["project_order"] == rows["clean"]["project_order"] and
                rows[name].get("events") == rows["clean"].get("events"), "Changed read order or write")


def full(paths, folder, files, row, *, retained=False, candidate=False):
    start = CLOCK()
    row["aux_before"] = bench.auxiliary_state(folder) if retained else {}
    replay.full(paths, folder, row, files, cold=not retained, candidate=candidate)
    row.update(engine_ms=row["ms"], ms=session.elapsed(start))
    return folder


def provenance(before, after, label):
    return dict(edits.identify(after), previous=edits.identify(before)["revision"],
                changed=sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k)),
                step=label, builds={})


def validate_hit(entry, before, after, row):
    require(not decline(before, after), "Unreviewed hit")
    names = graph(after)
    require(row["local_order"] == ["main.tex", "main.aux", "body.tex", *names, "main.aux"],
            "Replay changed auxiliary read order")
    require(entry["changed"] and row["aux"] == entry["builds"]["clean"]["aux"], "Unexpected hit")


def exercise(root, paths, manager, report, initial, revisions, *, memory=None):
    """Run one caller-supplied sequence. No lookup of a hard-coded project ID or paragraph."""
    root.mkdir()
    check_files(initial)
    retained, task = root / "retained", root / "worker"
    published = publication.Publication(root / "published")
    seed = report["seed"] = provenance({}, initial, "seed")
    evidence = {}
    for name, dest in (("retained", retained), ("session", task), ("clean", root / "cold")):
        row = seed["builds"][name] = {}
        full(paths, dest, initial, row, candidate=name == "session")
        sample(dest, initial, row, report, evidence.setdefault(name, []))
    compare(seed, report, evidence)
    begin = CLOCK()
    published.commit(published.begin(initial), seed, task)
    seed["builds"]["session"]["publish_ms"] = session.elapsed(begin)
    # Even an article with no references may have a one-pass seed. Obtain
    # the exact read order of the next pass with the settled aux present.
    settlement = report["settlement"] = {}
    full(paths, task, initial, settlement, retained=True, candidate=True)
    detail = []
    sample(task, initial, settlement, report, detail)
    require(not bench.differences(seed["builds"]["clean"], settlement), "Unstable seed")
    worker = session.Session(manager, paths["candidate"], task, chapters=True)
    try:
        try:
            start = CLOCK()
            if not trusted_seed(task, initial):
                raise session.Declined("seed-inputs")
            report["setup"] = worker.start()
            report["setup"]["ms"] = session.elapsed(start)
        except session.Declined as exc:
            report["setup"] = dict(reason=str(exc), ms=session.elapsed(start))
            worker.close()
        if memory:
            memory(worker, "ready")
        previous, source = seed, initial
        for i, (label, files) in enumerate(revisions):
            check_files(files)
            request = published.begin(files)
            entry = provenance(source, files, label)
            report["edits"].append(entry)
            evidence = {}
            entry["order"] = replay.ORDERS[i % len(replay.ORDERS)]
            for role in entry["order"]:
                row = entry["builds"][role] = {}
                if role == "session":
                    start = CLOCK()
                    reason = decline(initial, files) or report["setup"].get("reason")
                    try:
                        if reason or not worker.process:
                            raise session.Declined(reason or "worker-discarded")
                        replay.stage(task, files)
                        row.update(worker.replay(), decision="hit")
                        folder = task
                    except session.Declined as exc:
                        worker.close()
                        folder = full(paths, root / f"retry-{i}", files, row)
                        row.update(decision="fallback", reason=str(exc))
                    candidate = folder
                    row.update(ms=session.elapsed(start))
                    if memory:
                        memory(worker, label)
                elif role == "retained":
                    require(bench.auxiliary_state(retained) == previous["builds"][role]["aux"],
                            "Unverified retained inputs")
                    for key in source.keys() - files.keys():
                        (retained / key).unlink()
                    folder = full(paths, retained, files, row, retained=True)
                else:
                    folder = full(paths, root / f"clean-{i}", files, row)
                sample(folder, files, row, report, evidence.setdefault(role, []))
            row = entry["builds"]["session"]
            try:
                compare(entry, report, evidence)
                if row["decision"] == "hit":
                    validate_hit(entry, initial, files, row)
            except (ValueError, RuntimeError):
                # The independent cold build is available, but never pass a bad hit
                # as a success or replace the last verified result.
                published.cancel(request)
                entry["rejected"] = "comparison-failed"
                raise
            if i == 0:
                old = native.sha(published.pdf)
                new = published.begin(files)
                try:
                    published.commit(request, entry, candidate)
                except publication.Refused as e:
                    require(str(e) == "superseded" and native.sha(published.pdf) == old, "Lost old PDF")
                else:
                    raise RuntimeError("Published an obsolete request")
                request = new
            t = CLOCK()
            published.commit(request, entry, candidate)
            row["publish_ms"] = session.elapsed(t)
            previous, source = entry, files
            print("Chapter revision", label, row["decision"], row.get("reason", ""), flush=True)
    finally:
        worker.close()
    report["cost"] = {}
    for role in ("retained", "session"):
        sequence = [e["builds"][role] for e in [seed, *report["edits"]]]
        preparation = (report["setup"]["ms"] + settlement["ms"] + settlement["verify_ms"]
                       if role == "session" else 0)
        report["cost"][role] = round(sum(r["ms"] + r["verify_ms"] + r.get("publish_ms", 0)
                                         for r in sequence) + preparation, 3)
    report["hits"] = replay.summarize(report["edits"])
    return published
