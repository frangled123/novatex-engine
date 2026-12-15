#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Keep a local preview alive, compare every request with clean and retained originals."""

import argparse
import contextlib
import json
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
def editor(program, entry, output):
    process = subprocess.Popen([sys.executable, "-I", program, entry, "--output", output,
                                "--preview", "--stable-session"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               env=bench.ENV, text=True, encoding="utf-8")

    def send(seq):
        process.stdin.write(str(seq) + "\n")
        process.stdin.flush()
        line = process.stdout.readline()
        require(bool(line), "Editor exited")
        row = json.loads(line)
        require(row["seq"] == seq and row["verified"] is False, "Request mixup")
        return row

    try:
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
        path.parent.mkdir(exist_ok=True)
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


def faults(base, program):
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
    with editor(program, entry, dest) as send:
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
