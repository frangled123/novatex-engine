#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the actual stdin protocol, publication, retirement and full fallback."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

if __package__:
    from . import bench_edits as edits, novatex_cli as cli
else:
    import bench_edits as edits
    import novatex_cli as cli


def run(args):
    directory = args.output.resolve()
    directory.mkdir()
    report = {}
    with tempfile.TemporaryDirectory(dir=directory) as temporary:
        work = Path(temporary)
        source, target, cancel = work/"project", work/"published", work/"cancel"
        source.mkdir()
        entry, pdf = source/"main.tex", target/"main.pdf"
        cmd = [sys.executable, Path(__file__).with_name("develop.py"), entry,
               "--output", target, "--cancel-file", cancel]
        native = ["--profile", args.profile, "--twins", args.twins, "--probe", args.probe]

        def save(key, info):
            report[key] = info
            (directory/"checks.json").write_text(json.dumps(report, indent=1)+"\n")

        with subprocess.Popen([*cmd, *native, "--session"], text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as worker:
            def request(seq, name, ok):
                worker.stdin.write(f"{seq}\n")
                worker.stdin.flush()
                row = json.loads(worker.stdout.readline())
                cli.check(row["seq"] == seq and row["verified"] is ok, str(row)[-500:])
                if ok:
                    cli.check(row["mode"] == "development" and row["policy"] == "ABauto25"
                              and row["sha256"] == cli.digest(pdf)
                              and row["retained_passes"] == len(row["passes"]), str(row)[-500:])
                    save(name, row)
                else:
                    cli.check(cli.digest(pdf) == prior, "Failed request replaced last PDF")
                    save(name, dict(status=row["status"], preserved=prior))
                print(name, row["status"], [p["path"] for p in row.get("passes", [])], flush=True)
                return row

            for i, (name, files, changed) in enumerate(edits.history(), 1):
                for member in changed:
                    (source/member).write_bytes(files[member])
                row = request(i, name, True)
                cli.check(all((source/p).read_bytes() == b for p, b in files.items()), "Source changed")
            prior = cli.digest(pdf)
            cli.check(any(s["path"] == "body" for r in report.values() for s in r["passes"]),
                      "No body restoration observed")
            request(i, "stale", False)
            cancel.touch()
            request(i+1, "cancel", False)
            cancel.unlink()
            entry.write_bytes(files["main.tex"].replace(b"At dusk", br"\undefinedNovaCommand At dusk"))
            failure = request(i+2, "error", False)
            cli.check("undefinedNovaCommand" in failure["error"] and "main.tex:21:" in failure["error"],
                      "Missing error context or line number")
            entry.write_bytes(files["main.tex"])
            request(i+3, "repaired", True)
            worker.stdin.close()
            cli.check(worker.wait(timeout=60) == 0, "Preview did not shut down")
        for name, flags in (("missing", ["--profile", work/"missing"]), ("full", ["--full"])):
            row = json.loads(subprocess.check_output([*cmd, *flags], timeout=300))
            cli.check(row["mode"] == ("full" if name == "full" else "full-fallback") and
                      row["verified"] and row["sha256"] == cli.digest(pdf), "Missing full build")
            save(name, dict(mode=row["mode"], pages=row["pages"], sha256=row["sha256"],
                            calls=len(row["calls"]), fallback=bool(row.get("reason"))))
        cli.check(not (target/".busy").exists(), "Stranded output lock")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("twins", "probe", "profile", "output"):
        p.add_argument("--"+key, type=Path, required=True)
    run(p.parse_args())
