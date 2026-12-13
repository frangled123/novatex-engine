#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Adversarial replay and publication checks for the trusted Linux fixtures."""

import argparse
from contextlib import contextmanager
from pathlib import Path
import subprocess
import sys

if __package__:
    from . import bench, bench_edits, bench_session as replay, build_twins as native, publication, session
else:
    import bench
    import bench_edits
    import bench_session as replay
    import build_twins as native
    import publication
    import session


CONTROLS = {
    "font": br"\sffamily Sans sample.",
    "time": br"Date is \the\year.\the\month.\the\day. Time \number\time.",
    "random": br"\directlua{math.randomseed(719) tex.sprint('Draw ' .. math.random(100,999))}",
    "callback": br"""\directlua{luatexbase.add_to_callback('pre_linebreak_filter',
function(h) texio.write_nl('log','NOVA CALLBACK ACTIVE') return h end, 'novatex.probe')}""",
    "error": br"\errmessage{intentional isolation failure}",
}
OSCILLATE = br"""\makeatletter
\@ifundefined{Flip}{\immediate\write\@auxout{\string\gdef\string\Flip{1}}}{\newpage}
\makeatother
"""


def revision(case):
    sources = replay.original()
    if case in ("missing", "appeared"):
        sources["main.tex"] = (session.FIXTURE / "optional.tex").read_bytes()
        if case == "appeared":
            sources["local-note.tex"] = br"\AtBeginDocument{The gauge opened early.\par}"
    elif case == "oscillate":
        sources["body.tex"] = sources["body.tex"].replace(br"\newpage", OSCILLATE)
    elif case in CONTROLS:
        marker = br"\section{Evening"
        sources["body.tex"] = sources["body.tex"].replace(marker, CONTROLS[case] + b"\n" + marker)
    else:
        raise ValueError(case)
    return sources


def require(condition, why):
    if not condition:
        raise RuntimeError(why)


def observe(case, folder):
    text = " ".join(bench.run(["pdftotext", "main.pdf", "-"], folder).decode().split())
    log = (folder / "main.log").read_text().replace("\n", "")
    if case == "font":
        require("lmsans10-regular.otf" in log and "Sans sample." in text, "Missing new font")
    if case == "time":
        require("Date is 2025.1.1. Time 0." in text, "Unexpected fixed clock")
    if case == "random":
        require("Draw 983" in text, "Unexpected seeded draw on the pinned engine")
    if case == "callback":
        require("NOVA CALLBACK ACTIVE" in log, "Callback never ran")
    if case == "appeared":
        require("The gauge opened early." in text, "Missed newly present input")
    if case == "missing":
        require("The gauge opened early." not in text and
                "local-note.tex" not in (folder / "main.fls").read_text(), "Optional file was present")


class Checks:
    def __init__(self, out, paths, manager, report):
        self.out, self.paths, self.manager, self.report = out, paths, manager, report
        self.a = publication.Publication(out / "published-A")
        self.b = publication.Publication(out / "published-B")
        self.seed = replay.original()
        self.edited = replay.edit(self.seed, "first")

    @contextmanager
    def worker(self, name, *, missing=False, dependency=None):
        folder = self.out / ("worker-" + name)
        sources = revision("missing") if missing else self.seed
        seed = self.report["cold"][name] = {}
        replay.full(self.paths, folder, seed, sources, cold=True, candidate=True)
        replay.inspect(folder, seed, sources, self.report, [])
        if missing:
            observe("missing", folder)
        if dependency:
            # Synthetic recorder input. Never mutate the installed TeX tree.
            with (folder / "main.fls").open("a") as stream:
                stream.write(f"INPUT {dependency}\n")
        worker = session.Session(self.manager, self.paths["candidate"], folder, project=self.a)
        try:
            seed["startup"] = worker.start()
            yield worker
        finally:
            worker.close()

    def pair(self, worker, name, sources, reason=None, *, target=None):
        target = target or self.a
        ticket = target.begin(sources)
        print(name, reason or "hit", flush=True)
        entry = dict(bench_edits.identify(sources), case=name, request=ticket.number,
                     project=target.pdf.parent.name, builds={}, published=False,
                     source_date_epoch=bench.ENV["SOURCE_DATE_EPOCH"])
        self.report["checks"].append(entry)
        rows = entry["builds"]
        session_row = rows["session"] = {}
        try:
            task = replay.attempt(worker, self.paths, self.out / ("fallback-" + name),
                                  session_row, sources, project=target)
            require(session_row.get("reason") == reason, f"Wrong decision for {name}")
            clean = self.out / ("clean-" + name)
            rows["clean"] = {}
            replay.full(self.paths, clean, rows["clean"], sources, cold=True)
            evidence = {"session": [], "clean": []}
            for mode, folder in (("session", task), ("clean", clean)):
                replay.inspect(folder, rows[mode], sources, self.report, evidence[mode])
                observe(name, folder)
            replay.compare(entry, self.report, evidence, "clean", ["session"])
            for row in rows.values():
                row["status"] = "verified"
            target.commit(ticket, entry, task)
            require(native.sha(target.pdf) == session_row["pdf_sha256"], "Published wrong bytes")
            entry["published"] = True
            return ticket, entry, task
        finally:
            target.cancel(ticket)

    def failed(self, name):
        before = native.sha(self.a.pdf)
        sources = revision(name)
        print(name, "expect failure", flush=True)
        with self.worker(name) as worker:
            try:
                self.pair(worker, name, sources, "unreviewed-body")
            except RuntimeError as exc:
                entry = self.report["checks"].pop()
                self.report["failures"].append(entry)
                row = entry["builds"]["session"]
                require(entry["case"] == name and not entry["published"]
                        and row.get("reason") == "unreviewed-body", "Failed to reject unsafe replay")
                if name == "error":
                    require("intentional isolation failure" in str(exc) and row["passes"] == 1,
                            "Unexpected engine failure")
                else:
                    require("did not converge" in str(exc) and row["passes"] == bench.MAX_PASSES,
                            "Oscillating label escaped the pass limit")
            else:
                raise RuntimeError("Deliberately invalid input succeeded")
        require(native.sha(self.a.pdf) == before, "Failed attempt replaced the PDF")
        entry["preserved_pdf"] = before

    def run(self):
        with self.worker("sequence") as worker:
            first, a, folder = self.pair(worker, "A1", self.seed)
            _, b, _ = self.pair(worker, "B", self.edited)
            _, again, _ = self.pair(worker, "A2", self.seed)
            def pages(entry):
                return entry["builds"]["session"]["pages"]
            require(pages(a) == pages(again) and pages(a) != pages(b), "Stale A/B/A output")
            # A late completion from the first A has the right input digest but an old ticket.
            current = self.a.begin(self.seed)
            before = native.sha(self.a.pdf)
            try:
                self.a.commit(first, a, folder)
            except publication.Refused as exc:
                require(str(exc) == "superseded", "Wrong stale rejection")
                self.report["stale"] = str(exc)
            else:
                raise RuntimeError("Late completion accepted")
            self.a.cancel(current)
            self.pair(worker, "other-project", self.edited, "project-changed", target=self.b)
            require(native.sha(self.a.pdf) == before, "Other project overwrote A")

        with self.worker("return") as worker:
            self.pair(worker, "return-to-A", self.seed)
            self.pair(worker, "other-prefix", revision("missing"), "prefix-changed")
        with self.worker("missing") as worker:
            self.pair(worker, "appeared", revision("appeared"), "extra-file")
        for case in ("font", "time", "random", "callback"):
            with self.worker(case) as worker:
                self.pair(worker, case, revision(case), "unreviewed-body")

        dependency = self.out / "recorded.dat"
        dependency.write_bytes(b"old")
        with self.worker("dependency", dependency=dependency) as worker:
            dependency.write_bytes(b"new")
            self.pair(worker, "same-size-dependency", self.edited, "dependency-changed")
        with self.worker("aux") as worker:
            (worker.folder / "main.aux").write_bytes(br"\relax")
            self.pair(worker, "aux", self.edited, "aux-changed")
        with self.worker("environment") as worker:
            original = bench.ENV["SOURCE_DATE_EPOCH"]
            try:
                bench.ENV["SOURCE_DATE_EPOCH"] = "1735776000"
                self.pair(worker, "environment", self.seed, "environment-changed")
            finally:
                bench.ENV["SOURCE_DATE_EPOCH"] = original

        with self.worker("cancel") as worker:
            before = native.sha(self.a.pdf)
            pending = self.a.begin(self.edited)
            replay.stage(worker.folder, self.edited)
            worker.submit()
            try:
                worker.submit()
            except session.Declined as exc:
                require(str(exc) == "busy", "Unexpected reentry rejection")
            else:
                raise RuntimeError("Reentry allowed")
            self.a.cancel(pending)
            worker.close()
            require(native.sha(self.a.pdf) == before, "Cancellation replaced the PDF")
            self.report["cancelled"] = {"preserved_pdf": before, "published": False}
        for name in ("cancel", "error", "oscillate"):
            if name != "cancel":
                self.failed(name)
            with self.worker("retry-" + name) as worker:
                self.pair(worker, "retry-" + name, self.edited if name != "error" else self.seed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--session", type=Path, default=native.ROOT / "out/session")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("Requires the Linux session build")
    bench.ENV.pop("NOVATEX_SESSION", None)
    try:
        twins, variant = args.twins.resolve(), args.session.resolve()
        paths, baseline, record = session.engines(twins, variant)
        out = native.destination(args.output)
        manager, compiler = session.build_manager(out)
        report = bench.report_header(paths, 120, "session-isolation")
        report.update(build=baseline, experiment=record, manager=compiler, manifests={},
                      cold={}, checks=[], failures=[], checked=False)
        for name in (__file__, session.__file__, publication.__file__, replay.__file__, bench_edits.__file__):
            report["runner_sha256"][Path(name).name] = native.sha(Path(name))
        try:
            Checks(out, paths, manager, report).run()
            session.engines(twins, variant)
            report["checked"] = True
        finally:
            bench.save_report(report, out / "isolation.json")
        print("Isolation checks passed", len(report["checks"]), "verified pairs")
    except (OSError, KeyError, RuntimeError, ValueError, session.Declined, subprocess.SubprocessError) as exc:
        sys.exit(f"Isolation check failed. {exc}")


if __name__ == "__main__":
    main()
