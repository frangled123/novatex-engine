#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Offline, isolated installation and whole-document regression for the source archive."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

if __package__:
    from . import build_twins, canopy, package_preview as package
else:
    import build_twins
    import canopy
    import package_preview as package


def check(condition, explanation):
    if not condition:
        raise RuntimeError(explanation)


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
    stream = subprocess.run([sys.executable, "-I", program, short, "--output", root / "rapid",
                             "--preview", "--stable-session", "--overlap-checks"],
                            input="1\n2\n1\n", env=env, cwd=stage,
                            timeout=160, capture_output=True, text=True, check=True)
    first, second, refused = map(json.loads, stream.stdout.splitlines())
    check(first["status"] == second["status"] == "unverified" and refused["status"] == "failed"
          and first["decision"] == "cold" and second["decision"] in ("result", "cold")
          and build_twins.sha(root / "rapid" / second["output"]) == second["sha256"], "Session protocol")
    if second["decision"] == "result":
        check(first["sha256"] == second["sha256"] and not second["calls"], "Bad same-revision hit")
    else:
        check(first.get("retired") and second["calls"], "Unexpected session fallback")
    print("Verified stable CLI", second["decision"], first.get("retired", "-"), "and stale request", flush=True)
    print("Session evidence", first.get("evidence_issue", "complete"), second.get("evidence_issue", "complete"),
          flush=True)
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
