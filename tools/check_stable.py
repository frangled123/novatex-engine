#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Keep a local preview alive, compare every request with clean and retained originals."""

import argparse
import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

if __package__:
    from . import bench_daily as daily
else:
    import bench_daily as daily

bench, require = daily.bench, daily.require


@contextlib.contextmanager
def editor(program, entry, output, *, switches=(), cwd=None, env=bench.ENV):
    process = subprocess.Popen([sys.executable, "-I", program, entry, "--output", output,
                                "--preview", "--stable-session", *switches],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=cwd,
                               env=env, text=True, encoding="utf-8")

    def send(seq):
        process.stdin.write(str(seq) + "\n")
        process.stdin.flush()
        line = process.stdout.readline()
        require(bool(line), "Editor exited")
        row = json.loads(line)
        require(row["seq"] == seq and row["verified"] is False, "Request mixup")
        return row

    try:
        send.pid = process.pid
        yield send
    finally:
        process.stdin.close()
        try:
            require(process.wait(timeout=30) == 0, "Editor failed")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stdout.close()


def project(value, parts="abc", grow=False):
    data = {"a": r"\section{Inlet}\label{start}Closing on page~\pageref{end}.",
            "b": "Records. " + (r"\newpage\section{Extra}Another point." if grow else ""),
            "c": r"\section{Closing}\label{end}Inlet on page~\pageref{start}. Reading " + str(value) + ".",
            "d": r"\section{Gauge}New gauge."}
    files = {"notes/" + key + ".tex": data[key].encode() for key in parts}
    body = "\\newpage\n".join("\\input{" + k + "}\n" for k in files)
    src = r"\documentclass{article}\begin{document}" + "\n" + body + r"\end{document}"
    return {"main.tex": src.encode(), **files}


def echo(delay):
    """An original two-file worksheet, with the computed answer edited too."""
    root = bench.ROOT / "benchmarks/echo"
    files = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*.tex")}
    name = "data/echo.tex"
    data = files[name]
    for token, value in (("20", str(delay)), ("3.40", f"{delay*17/100:.2f}")):
        old = (r"\(" + token + r"\)").encode()
        require(data.count(old) == 1, "Ambiguous echo reading")
        data = data.replace(old, (r"\(" + value + r"\)").encode())
    files[name] = data
    return files


def math_trace(repeats):
    for i in range(repeats+1):
        files = echo(20+i)
        yield "edit" if i else "first", files
        if i in (0, repeats//2, repeats):
            yield "unchanged", files
    yield "undo", echo(20)


def trace(repeats):
    yield "first", project(20)
    for i in range(repeats):
        yield "edit", project(21+i)
        yield "unchanged", project(21+i)
    yield "grow", project(22, grow=True)
    yield "stable", project(23, grow=True)
    yield "insert", project(24, "adbc")
    yield "reorder", project(25, "cdba")
    yield "remove", project(26, "cba")
    yield "undo", project(25, "cdba")
    yield "redo", project(26, "cba")
    for i in range(3):
        yield "settle", project(26, "cba")
    yield "corrupt-aux", project(26, "cba")
    yield "corrupt-draft", project(26, "cba")


def stage(folder, files, main="main.tex"):
    folder.mkdir(exist_ok=True)
    for p in folder.rglob("*.tex"):
        if p != folder / main and p.relative_to(folder).as_posix() not in files:
            p.unlink()
    for k, v in files.items():
        path = folder / (main if k == "main.tex" else k)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file() or path.read_bytes() != v:
            path.write_bytes(v)


def check(row, label):
    require(row["status"] == "unverified", row.get("error", "Missing draft"))
    if row["decision"] == "cold" and row["reason"] in ("setup-cooldown", "cold"):
        require(len(row["calls"]) >= 2 and not label.startswith("corrupt"), "Expected a fresh build")
        return
    if label == "unchanged":
        require(row["decision"] == "result" and not row["calls"], "Missed unchanged revision")
    if label in ("edit", "stable"):
        require(row["decision"] == "retained" and len(row["calls"]) == 1, "Unexpected cold build")
    if label == "grow":
        require(len(row["calls"]) >= 2 and row["pages"] == 4, "Missed backward propagation")
    if label in ("insert", "reorder", "remove", "undo", "redo"):
        require(row["decision"] == "cold" and row["reason"] in ("input-order-changed", "setup-cooldown", "cold"),
                "Stale lookup order")
    if label.startswith("corrupt"):
        expected = "private-state-changed" if label.endswith("aux") else "draft-changed"
        require(row["reason"] == expected, "Accepted corrupted state")


def faults(base, program, *, switches=()):
    if __package__:
        from .check_chapters import square
    else:
        from check_chapters import square
    source, dest = base / "faults", base / "drafts"
    source.mkdir()
    entry = source / "main.tex"
    assets = {"local.sty": br"\newcommand{\marker}{Harbor A}", "tile.png": square(32)}
    for name, data in assets.items():
        (source / name).write_bytes(data)

    def font(name):
        path = subprocess.check_output(["kpsewhich", name], text=True).strip()
        require(path, "Missing test font")
        (source / "reading.otf").write_bytes(Path(path).read_bytes())

    font("lmroman10-regular.otf")
    entry.write_bytes(br"""\documentclass{article}
\usepackage{local,graphicx,fontspec}
\setmainfont{reading.otf}
\begin{document}
\marker\qquad\includegraphics[width=12mm]{tile.png}
\directlua{local f=assert(io.open("reading.events","w")); f:write("harbor"); f:close()}
\end{document}
""")
    with editor(program, entry, dest, switches=switches) as send:
        def current(n):
            row = send(n)
            require(row["status"] == "unverified" and row["decision"] == "cold" and row["calls"]
                    and row["reason"] == "unsupported-project", "Unsafe reuse with Lua and files")
            path = dest / row["output"]
            proof = daily.check_pdf(path)
            _, ref = daily.invoke(program, source, base / "control", ["--full"])
            require(not bench.differences(proof, daily.check_pdf(ref)), "Unsupported project mismatch")
            return proof["pages"][0]

        start = current(1)
        (source / "local.sty").write_bytes(assets["local.sty"].replace(b"A", b"B"))
        package = current(2)
        require(start["text"] != package["text"], "Old package")
        (source / "tile.png").write_bytes(square(221))
        image = current(3)
        require(image["pixels"] != package["pixels"] and image["text"] == package["text"], "Old image")
        font("lmsans10-regular.otf")
        other = current(4)
        require(other["fonts"] != image["fonts"], "Old font")
        require(current(5) == other, "Unchanged Lua project mismatch")
    print("Checked cold package, image, font, Lua writes and repeated full fallback", flush=True)
    lookup_faults(base, program, switches=switches)


def lookup_faults(base, program, *, switches=()):
    """Exercise real kpathsea precedence without changing the installed distribution."""
    first, later, project = (base / d for d in ("first", "later", "paper"))
    first.mkdir()
    later.mkdir()
    stage(project, {"main.tex": br"\documentclass{article}\begin{document}Harbor.\end{document}"})
    original = subprocess.check_output(["kpsewhich", "article.cls"], text=True).strip()
    (later / "stock.tex").write_bytes(Path(original).read_bytes())
    shadow = first / "article.cls"
    env = dict(bench.ENV, TEXINPUTS=os.pathsep.join((".", first.as_posix(), later.as_posix(), "")))
    dest = base / "lookup"
    with editor(program, project / "main.tex", dest, env=env, switches=["--overlap-checks", *switches]) as send:
        def read(seq, expected):
            row = send(seq)
            require(row["status"] == "unverified" and row["decision"] == expected, "Unexpected lookup result")
            if seq > 2 and expected == "cold":
                require(row["reason"] == "lookup-or-resource-changed" and row["calls"], "Stale class lookup")
            return daily.check_pdf(dest / row["output"])["pages"][0]["text"]

        before = read(1, "cold")
        require(read(2, "result") == before, "Changed result")
        data = br"\input{stock.tex}\AtBeginDocument{Pier A. }"
        shadow.write_bytes(data)
        changed = read(3, "cold")
        require(changed != before and read(4, "result") == changed, "Earlier class missed")
        stamp = shadow.stat()
        swap = first / "replacement"
        swap.write_bytes(data.replace(b"Pier A", b"Pier B"))
        os.replace(swap, shadow)
        os.utime(shadow, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        replaced = read(5, "cold")
        require(replaced != changed and read(6, "result") == replaced, "Replacement missed")
        shadow.unlink()
        require(read(7, "cold") == before, "Missing dependency did not restore the original class")
    print("Verified earlier class, same-size replacement with restored mtime and disappearance", flush=True)


def run(args):
    base = daily.build_twins.destination(args.output)
    program = base / "editor.pyz"
    daily.package_preview.manage("build", program)
    if args.faults:
        return faults(base, program)
    project_dir = base / "实测 field notes"
    entry = project_dir / "讲义 甲.tex"
    output = base / "preview"
    engine = bench.executable("lualatex")
    report = dict(checked=False, rows=[], cli=daily.build_twins.sha(program), host=bench.measurements.host())
    groups = ["clean", "retained", "session"]
    stage(project_dir, project(20), entry.name)
    start = time.monotonic()
    try:
        with editor(program, entry, output) as send:
            startup = 1000*(time.monotonic()-start)
            for i, (label, files) in enumerate(trace(args.runs)):
                order = groups[i % 3:] + groups[:i % 3] if i else groups[::-1]
                item = dict(label=label, order=order, builds={}, **daily.bench_edits.identify(files))
                report["rows"].append(item)
                proofs = {}
                for key in order:
                    if key == "session":
                        stage(project_dir, files, entry.name)
                        if label == "corrupt-aux":
                            aux, = (output / ".novatex").rglob("*.aux")
                            aux.write_bytes(br"\input{absent}")
                        if label == "corrupt-draft":
                            (output / ".novatex/preview.pdf").write_bytes(b"not a PDF")
                        t = time.monotonic()
                        row = send(i+1)
                        row["ms"] = round(1000*(time.monotonic()-t) + (0 if i else startup), 3)
                        item["builds"][key] = row
                        check(row, label)
                        path = output / row["output"]
                        require(daily.build_twins.sha(path) == row["sha256"], "Wrong bytes")
                    else:
                        folder = base / (key if key == "retained" else f"clean-{i}")
                        stage(folder, files)
                        before = bench.auxiliary_state(folder) or None
                        row = item["builds"][key] = {}
                        bench.compile_project(engine, folder, row, before)
                        path = folder / "main.pdf"
                    proofs[key] = daily.check_pdf(path)
                for proof in proofs.values():
                    require(not bench.differences(proofs["clean"], proof)
                            and proofs["clean"]["glyphs"] == proof["glyphs"], "Session mismatch")
                item["differences"] = []
                event = item["builds"]["session"]
                print("Session", i, label, event["decision"], event.get("reason", "-"), len(event["calls"]),
                      event.get("retired", "-"), event["ms"], flush=True)
            target = output / ".novatex/preview.pdf"
            before = daily.build_twins.sha(target)
            require(send(i+1)["status"] == "failed" and daily.build_twins.sha(target) == before, "Old request")
            entry.write_bytes(br"\documentclass{article}\begin{document}\Invalid\end{document}")
            require(send(i+2)["status"] == "failed" and daily.build_twins.sha(target) == before, "Error replaced PDF")
            stage(project_dir, files, entry.name)
            require(send(i+3)["decision"] == "cold", "Stale recovery")
            before = program.read_bytes()
            try:
                program.write_bytes(before + b"changed")
                require("restart" in send(i+4)["error"], "Reused old CLI version")
            finally:
                program.write_bytes(before)
        require(not list((output / ".novatex").glob("edit-*")), "Private work tree retained")
        report["totals_ms"] = {k: round(sum(e["builds"][k]["ms"] for e in report["rows"]), 3) for k in groups}
        for step in ("edit", "unchanged"):
            rows = [e["builds"] for e in report["rows"] if e["label"] == step]
            report[step] = {k: bench.summary([r[k] for r in rows]) for k in groups}
            report[step]["retained_over_session"] = daily.bench_experiment.ratio(
                [(e["retained"], e["session"]) for e in rows])
        decisions = [r["builds"]["session"]["decision"] for r in report["rows"]]
        require("retained" in decisions and "result" in decisions, "No demonstrated reuse")
        report["checked"] = True
        print("Session totals", report["totals_ms"], flush=True)
    finally:
        bench.save_report(report, base / "session.json")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--faults", action="store_true")
    cli.add_argument("--runs", type=int, default=2)
    opts = cli.parse_args()
    if not 1 <= opts.runs <= 100:
        cli.error("Select 1..100 repeated edits")
    run(opts)
