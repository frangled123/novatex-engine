#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Offline, isolated installation and whole-document regression for the source archive."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

if __package__:
    from . import build_twins, canopy, check_stable as stable, package_preview as package
else:
    import build_twins
    import canopy
    import check_stable as stable
    import package_preview as package


def check(condition, explanation):
    if not condition:
        raise RuntimeError(explanation)


def sequence(program, stage, env, entry, output, leaf, amended, label):
    """Check a live process, including a same-size edit with the original mtime."""
    cancel = stage / "stop"
    source = leaf.read_bytes()
    stamp = leaf.stat()
    check(len(source) == len(amended) and source != amended, "Invalid edit")
    switches = ["--overlap-checks", "--cancel-file", cancel]
    if label == "article":
        switches.append("--layout-aux")
    if label == "math":
        switches.extend(["--engine-session", stage / "no-engine-here", "--parallel-lookups"])
    with stable.editor(program, entry, output, cwd=stage, env=env, switches=switches) as send:
        def read(seq):
            row = send(seq)
            check(row["status"] == "unverified", "Expected a complete draft")
            pdf = output / row["output"]
            check(build_twins.sha(pdf) == row["sha256"], "Changed preview")
            return row, stable.daily.check_pdf(pdf)

        first, before = read(1)
        if label == "math":
            expected = "session-unavailable" if sys.platform == "linux" else "linux-only"
            check(first["engine_session"] == dict(decision="fallback", reason=expected),
                  "Unexpected engine recovery on this host")
            check(first["lookup_groups"] <= 1, "Unsupported engine split a search")
            print("Engine session fallback", expected, flush=True)
        second, same = read(2)
        check(first["decision"] == "cold" and not stable.bench.differences(before, same)
              and before["glyphs"] == same["glyphs"], "Cold start or repeat mismatch")
        if second["decision"] == "result":
            check(first["sha256"] == second["sha256"] and not second["calls"], "Bad same-revision hit")
        else:
            check(second["decision"] == "cold" and second["calls"]
                  and (first.get("retired") or second["reason"] == "lookup-or-resource-changed"),
                  "Unexplained session fallback")
        leaf.write_bytes(amended)
        os.utime(leaf, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        edit, changed = read(3)
        check(edit["calls"] and edit["decision"] in ("retained", "cold")
              and edit["revision"] != second["revision"] and changed["glyphs"] != same["glyphs"]
              and any("pixels" in s for s in stable.bench.differences(same, changed)), "Lost real edit")
        leaf.write_bytes(source)
        restored, after = read(4)
        check(restored["revision"] == first["revision"] and restored["calls"]
              and not stable.bench.differences(before, after) and before["glyphs"] == after["glyphs"],
              "Incorrect undo")
        pdf = output / restored["output"]
        check(send(3)["status"] == "failed" and build_twins.sha(pdf) == restored["sha256"], "Stale request")
        cancel.touch()
        check("cancelled" in send(5)["error"] and build_twins.sha(pdf) == restored["sha256"], "Cancellation")
        cancel.unlink()
        if label == "article":
            leaf.write_bytes(source.replace(b"Tide", b"\n\\InvalidReading\nTide"))
            check("letter.tex:2:" in send(6)["error"] and build_twins.sha(pdf) == restored["sha256"],
                  "Error location or last successful preview lost")
            leaf.write_bytes(source)
            recovered, retry = read(7)
            check(recovered["decision"] == "cold" and not stable.bench.differences(before, retry)
                  and before["glyphs"] == retry["glyphs"], "Stale state survived error recovery")
            print("Verified stable CLI", second["decision"], first.get("retired", "-"),
                  "and stale request", flush=True)
            try:
                leaf.write_bytes(source.replace(br"\begin", br"\setlength{\parindent}{0pt}\begin"))
                layout, adjusted = read(8)
                check(layout["calls"] and adjusted["pages"][0]["text"] == before["pages"][0]["text"]
                      and adjusted["pages"][0]["positions"] != before["pages"][0]["positions"],
                      "Paragraph setting did not reach the installed preview")
                if layout["layout_aux"] == "seeded":
                    check(len(layout["calls"]) == 1 and layout["calls"][0]["end"] == "stable",
                          "Layout auxiliary did not converge")
                else:
                    check(layout["decision"] == "cold" and len(layout["calls"]) >= 2,
                          "Unexpected layout recovery")
                print("Installed paragraph change", layout["layout_aux"], len(layout["calls"]),
                      layout.get("reason", "-"), flush=True)
            finally:
                leaf.write_bytes(source)
        print("Session trace", label, *(r["decision"] + "/" + str(len(r["calls"])) + "/" +
              r.get("evidence_issue", r.get("retired", r.get("reason", "ok")))
              for r in (first, second, edit, restored)), flush=True)


def run(args):
    root = build_twins.destination(args.output)
    prefix, project, output = root / "prefix", root / "field notes", root / "published"
    program = prefix / package.PROGRAM
    package.manage("build", root / "control.pyz")
    package.manage("install", prefix)
    check(program.read_bytes() == (root / "control.pyz").read_bytes(), "Different archive")
    env = {key: value for key, value in os.environ.items() if not key.startswith("PYTHON")}
    stage = root / "empty"
    stage.mkdir()

    def execute(*argv, success=True):
        p = subprocess.run([sys.executable, "-I", program, *argv], cwd=stage, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=240)
        check((p.returncode == 0) == success, f"Unexpected status {p.returncode} {p.stderr[-1200:]}")
        return p.stdout if success else p.stderr

    print("Testing", execute("--version").strip(), json.loads(execute("--doctor"))["tools"]["lualatex"]["version"])
    shutil.copytree(package.ROOT / "benchmarks/edits", project)
    entry = project / "survey.tex"
    (project / "main.tex").rename(entry)
    (project / "tables").mkdir()
    entry.write_bytes(entry.read_bytes().replace(b"{tide.tex}", b"{tables/tide.tex}"))
    chapter = project / "tables/tide.tex"
    (project / "tide.tex").rename(chapter)
    source = chapter.read_bytes()
    base = [entry, "--output", output]
    a = json.loads(execute(*base))
    pdf = output / "survey.pdf"
    check(a["verified"] and a["mode"] == "full" and a["pages"] == 2 and len(a["passes_ms"]) >= 2
          and build_twins.sha(pdf) == a["sha256"], "First publication failed")
    check(len(a["calls"]) == len(a["clean_passes_ms"]) + len(a["passes_ms"])
          and a["calls"][0]["end"] == "rerun-requested", "Missing engine call trace")
    draft = json.loads(execute(*base, "--preview"))
    check(not draft["verified"] and draft["status"] == "unverified"
          and len(draft["calls"]) >= 2 and draft["calls"][-1]["end"] == "stable"
          and build_twins.sha(output / draft["output"]) == draft["sha256"]
          and build_twins.sha(pdf) == a["sha256"], "Preview changed the verified PDF")
    cancel = root / "cancel"
    cancel.touch()
    check("cancelled" in execute(*base, "--preview", "--audit", "--cancel-file", cancel, success=False)
          and build_twins.sha(pdf) == a["sha256"], "Cancelled audit replaced a PDF")
    plain = root / "plain"
    plain.mkdir()
    short = plain / "letter.tex"
    short.write_bytes(br"\documentclass{article}\begin{document}Tide 76.\end{document}")
    native = json.loads(execute(short, "--output", root / "rapid", "--native", "--overlap-checks"))
    check(not native["verified"] and native["status"] == "native" and len(native["calls"]) == 1
          and native["calls"][0]["end"] == "plain-article", "Unexpected simple document pass")
    print("Verified CLI single pass, reference convergence, separate draft and cancellation", flush=True)
    sequence(program, stage, env, short, root / "rapid", short,
             short.read_bytes().replace(b"76", b"79"), "article")
    echo = root / "echo"
    stable.stage(echo, stable.echo(20))
    check("belongs to another project" in execute(echo / "main.tex", "--output", root / "rapid", success=False),
          "Project switch reused another draft")
    name = "data/echo.tex"
    # Two independent correctness checks with distinct sources, workspaces and outputs.
    # No timing pairs run here. The PDF readers in the main check run in child processes.
    math_stage = root / "isolated"
    math_stage.mkdir()
    with ThreadPoolExecutor(max_workers=1) as pool:
        trial = pool.submit(sequence, program, math_stage, env, echo / "main.tex", root / "math",
                            echo / name, stable.echo(21)[name], "math")
        chapter.write_bytes(source + b"\nA new low tide.\n")
        b = json.loads(execute(*base, "--candidate", root / "absent"))
        check(b["mode"] == "full-fallback" and b["revision"] != a["revision"] and b["sha256"] != a["sha256"]
              and b["sha256"] == build_twins.sha(pdf), "Missing original fallback")
        # Exercise a real semantic difference with valid, converged PDFs in both directories.
        chapter.write_bytes(source + br"""
\directlua{if lfs.currentdir():match("candidate$") then tex.sprint("Wrong reading.") end}
""")
        wrong = json.loads(execute(*base, "--candidate", "lualatex"))
        check(wrong["mode"] == "full-fallback" and "p1 text" in wrong["reason"]
              and "p1 pixels" in wrong["reason"] and build_twins.sha(pdf) == wrong["sha256"],
              "A changed candidate PDF escaped independent comparison")
        chapter.write_bytes(source)
        candidate = str(args.candidate.absolute()) if args.candidate else "lualatex"
        c = json.loads(execute(*base, "--candidate", candidate))
        check(c["mode"] == "candidate" and build_twins.sha(pdf) == c["sha256"], "Candidate rejected")
        chapter.write_bytes(b"\\InvalidReading\n")
        error = execute(*base, success=False)
        check("tide.tex:1:" in error and build_twins.sha(pdf) == c["sha256"], "Damaged previous publication")
        chapter.write_bytes(source)
        (output / ".busy").write_text("other")
        execute(*base, success=False)
        check(build_twins.sha(pdf) == c["sha256"], "Concurrent replacement")
        (output / ".busy").unlink()
        execute(entry, "--output", project, success=False)
        check(not (project / "survey.pdf").exists() and chapter.read_bytes() == source, "Wrote original project")
        check(set(project.rglob("*")) == {entry, chapter, project / "tables"}, "Generated project files")
        trial.result()
    check(not list(math_stage.iterdir()), "Math installation debris")
    report = canopy.stage(root / "canopy")
    result = json.loads(execute(report, "--output", root / "field-copy", "--native"))
    warning = "Package canopy Warning: Synthetic observations only on input line "
    line = next(n for n, s in enumerate((report.parent / "rounds.tex").read_bytes().splitlines(), 1)
                if s.startswith(br"\PackageWarning"))
    check(result["status"] == "native" and not result["verified"] and result["pages"] == 9
          and warning + str(line) + "." in result["warnings"]
          and build_twins.sha(root / "field-copy" / result["output"]) == result["sha256"]
          and not (report.parent / "main.events").exists(), "Missing canopy warning or CLI isolation")
    print("Verified native CLI canopy", result["pages"], "pages, warning at rounds.tex", line, flush=True)
    package.manage("uninstall", prefix)
    check(not prefix.exists() and not list(stage.iterdir()), "Installation debris")
    print("Verified isolated preview install, full, fallback, candidate, error, busy and uninstall", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--candidate", type=Path)
    run(cli.parse_args())
