#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""One Linux shipout boundary. Reflow the entire suffix and verify every page."""

import argparse
from contextlib import contextmanager
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import unicodedata

if __package__:
    from . import bench, bench_edits, bench_session as replay, build_twins as native, publication, session
else:
    import bench
    import bench_edits
    import bench_session as replay
    import build_twins as native
    import publication
    import session

FIXTURE = native.ROOT / "benchmarks/history"
PREFIX = {
    "global": (b"Copper Reach", b"Silver Reach"),
    "float": (b"north pier", b"south pier"),
    "footnote": (b"Pencil marks", b"Ink marks"),
    "contents": (b"Morning watch", b"Dawn watch"),
}
TAIL = {
    "last": (b"seven charts", b"eleven charts"),
    "repaginate": (br"\section{Return sheet}",
                   b"A delayed sounding required a separate sheet.\n\\clearpage\n\\section{Return sheet}"),
}
FAULTS = {"toc-drift": "toc-changed", "pdf-drift": "output-prefix-changed"}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def revision(case):
    sources = {name: (FIXTURE / name).read_bytes() for name in ("main.tex", "body.tex")}
    if case in ("seed", "undo", *FAULTS):
        return sources
    name, edits = ("main.tex", PREFIX) if case in PREFIX else ("body.tex", TAIL)
    old, new = edits[case]
    require(sources[name].count(old) == 1, "Ambiguous edit")
    sources[name] = sources[name].replace(old, new)
    return sources


def check_content(pages, aux, toc, sources):
    main, body = sources["main.tex"], sources["body.tex"]
    target = 23 if TAIL["repaginate"][1] in body else 22
    require(len(pages) == target, "Unexpected page count")
    text = [unicodedata.normalize("NFKC", " ".join(page["words"])) for page in pages]
    require(aux.count(br"\newlabel{terminal}") == 1 and
            (br"\newlabel{terminal}{{3.1}{" + str(target).encode() + b"}") in aux,
            "Wrong terminal label")
    require(toc.count(b"Return sheet") == 1 and
            (b"{3.1}Return sheet}{" + str(target).encode() + b"}") in toc,
            "Wrong contents entry")
    require(re.search(r"3\.1 Return sheet[. ·]+" + str(target) + r"\b", text[0]),
            "Wrong printed contents page")
    require(f"return sheet is section 3.1 on page {target}." in text[1],
            "Wrong forward reference in chapter one")
    for number in range(1, 19):
        require(f"Transect code {number} " in text[number + 1], "Missing survey page")
    for case, (old, new) in PREFIX.items():
        wanted, stale = (old, new) if old in main else (new, old)
        indices = {"global": (1, 2, 19, 20, -1), "contents": (0, 1)}.get(case, (1,))
        require(all(wanted.decode() in text[i] and stale.decode() not in text[i] for i in indices),
                f"Stale {case} content")
    old, new = TAIL["last"]
    wanted, stale = (old, new) if old in body else (new, old)
    require("Evening watch" in text[20] and "Return sheet" in text[-1]
            and wanted.decode() in text[-1] and stale.decode() not in text[-1],
            "Stale suffix")
    if target == 23:
        require("A delayed sounding" in text[21], "Missing inserted page")
    return target


def inspect(folder, sources, row, report):
    require(all((folder / name).read_bytes() == data for name, data in sources.items()),
            "Revision changed during build")
    evidence = []
    row["manifest_sha256"] = bench.measurements.register_inputs(folder, report["manifests"])
    row.update(bench.fingerprint(folder / "main.pdf", report["dpi"],
                                 include_words=True, evidence=evidence))
    row["terminal_page"] = check_content(row["pages"], (folder / "main.aux").read_bytes(),
                                         (folder / "main.toc").read_bytes(), sources)
    for page in row["pages"]:
        del page["words"]
    return evidence


def prefix_evidence(folder, stats):
    recorder = (folder / "main.fls").read_text().splitlines()
    reads = [line[6:].removeprefix("./") for line in recorder if line.startswith("INPUT ")
             and not Path(line[6:]).is_absolute()]
    pdf = (folder / "main.pdf").read_bytes()
    require(reads == ["main.tex", "main.aux", "main.toc"] and stats["prefix_pages"] == 20
            and stats["open_files"] == 6 and len(pdf) == stats["prefix_pdf_bytes"] > 0
            and pdf.startswith(b"%PDF-") and b"%%EOF" not in pdf, "Unverified execution boundary")
    stats.update(local_reads=reads, prefix_pdf_sha256=bench.sha(pdf))


def reject_stale_pass(folder, entry, publisher, ticket):
    """Replay the bad first pass against the successful fallback's publication ticket."""
    require(entry["rejected_aux"] == entry["builds"]["clean"]["aux"],
            "Expected current auxiliary files on the stale pass")
    pages = bench.run(["pdftotext", "-f", "1", "-l", "2", "main.pdf", "-"], folder).decode().split("\f")
    first, second = (" ".join(page.split()) for page in pages[:2])
    require(re.search(r"3\.1 Return sheet[. ·]+22\b", first)
            and "return sheet is section 3.1 on page 22." in second,
            "Did not expose both stale page numbers")
    before = native.sha(publisher.pdf)
    try:
        publisher.commit(ticket, entry, folder)
    except publication.Refused as exc:
        require(str(exc) == "pdf-changed" and native.sha(publisher.pdf) == before,
                "Wrong refusal or changed last good PDF")
        entry["rejected_pass"] = dict(reason=str(exc), printed_page=22,
                                      pdf_sha256=native.sha(folder / "main.pdf"))
    else:
        raise RuntimeError("Published a PDF with stale references")


class Checks:
    def __init__(self, out, paths, manager, report):
        self.out, self.paths, self.manager, self.report = out, paths, manager, report
        self.publisher = publication.Publication(out / "published")
        self.seed = out / "seed"

    @contextmanager
    def worker(self, case):
        folder = self.out / ("worker-" + case)
        shutil.copytree(self.seed, folder)
        seed = self.report["checks"][0]["builds"]["session"]
        require(bench.auxiliary_state(folder) == seed["aux"] and
                native.sha(folder / "main.pdf") == seed["pdf_sha256"], "Unverified seed")
        worker = session.Session(self.manager, self.paths["candidate"], folder, history=True)
        try:
            stats = self.report["startup"][case] = worker.start()
            prefix_evidence(folder, stats)
            stats["consumed_aux"] = seed["aux"]
            yield worker
        finally:
            worker.close()

    def pair(self, case, worker=None, reason=None):
        sources = revision(case)
        ticket = self.publisher.begin(sources)
        index = len(self.report["checks"])
        order = ["clean", "session"] if index % 2 == 0 else ["session", "clean"]
        entry = dict(bench_edits.identify(sources), case=case, order=order, builds={}, published=False)
        if worker:
            prior = {name: (worker.folder / name).read_bytes() for name in sources}
            entry["previous"] = bench_edits.identify(prior)["revision"]
        self.report["checks"].append(entry)
        rows, evidence = entry["builds"], {}
        print(case, *order, flush=True)
        for mode in order:
            row = rows[mode] = {}
            if mode == "clean":
                folder = self.out / ("clean-" + case)
                replay.full(self.paths, folder, row, sources, cold=True)
            elif worker is None:
                task = folder = self.seed
                replay.full(self.paths, folder, row, sources, cold=True, candidate=True)
                row["decision"] = "disabled"
            else:
                task = folder = replay.attempt(worker, self.paths, self.out / ("fallback-" + case),
                                               row, sources)
                require(row.get("reason") == reason and row["decision"] == ("fallback" if reason else "hit"),
                        f"Wrong decision for {case}: {row.get('reason')}")
                if not reason:
                    row["reused_pages"] = 20
                if case == "repaginate":
                    # Never publish this first attempt. It consumed the earlier
                    # page number in chapter one and wrote a new terminal label.
                    changed = entry["rejected_aux"] = bench.auxiliary_state(worker.folder)
                    old = self.report["checks"][0]["builds"]["session"]["aux"]
                    require(all(changed[k] != old[k] for k in (".aux", ".toc")),
                            "Missing page propagation in discarded pass")
            start = time.perf_counter_ns()
            evidence[mode] = inspect(folder, sources, row, self.report)
            row["verify_ms"] = session.elapsed(start)
        replay.compare(entry, self.report, evidence, "clean", ["session"])
        if case == "repaginate":
            original = self.report["checks"][0]["builds"]["clean"]["pages"]
            require(all(rows["clean"]["pages"][i]["text"] != original[i]["text"] for i in (0, 1)),
                    "Missing propagation to contents or first chapter")
        for row in rows.values():
            row["status"] = "verified"
        if case == "repaginate":
            reject_stale_pass(worker.folder, entry, self.publisher, ticket)
        self.publisher.commit(ticket, entry, task)
        require(native.sha(self.publisher.pdf) == rows["session"]["pdf_sha256"], "Wrong published PDF")
        entry["published"] = True
        print(case, rows["session"]["decision"], reason or "", rows["clean"]["terminal_page"],
              "pages verified", flush=True)

    def run(self):
        self.pair("seed")
        with self.worker("suffix") as worker:
            self.pair("last", worker)
            self.pair("undo", worker)
            self.pair("repaginate", worker, "rerun-required")
        for case in PREFIX:
            with self.worker(case) as worker:
                self.pair(case, worker, "prefix-changed")
        for case, reason in FAULTS.items():
            with self.worker(case) as worker:
                if case == "toc-drift":
                    (worker.folder / "main.toc").write_bytes(b"stale contents")
                else:
                    with (worker.folder / "main.pdf").open("r+b") as pdf:
                        pdf.write(b"!")  # same inode and size, different prefix
                self.pair(case, worker, reason)
        rows = [item["builds"]["session"] for item in self.report["checks"]]
        self.report["summary"] = dict(pairs=len(rows), pages=sum(len(r["pages"]) for r in rows),
                                      hits=sum(r["decision"] == "hit" for r in rows),
                                      fallbacks=sum(r["decision"] == "fallback" for r in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--session", type=Path, default=native.ROOT / "out/session")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("History replay requires the Linux session build")
    bench.ENV.pop("NOVATEX_SESSION", None)
    try:
        twins, variant = args.twins.resolve(), args.session.resolve()
        paths, baseline, record = session.engines(twins, variant)
        out = native.destination(args.output)
        manager, compiler = session.build_manager(out)
        report = bench.report_header(paths, 120, "history")
        report.update(build=baseline, experiment=record, manager=compiler,
                      startup={}, checks=[], manifests={}, checked=False)
        for filename in (__file__, replay.__file__, session.__file__, publication.__file__):
            report["runner_sha256"][Path(filename).name] = native.sha(Path(filename))
        try:
            Checks(out, paths, manager, report).run()
            session.engines(twins, variant)
            report["checked"] = True
        finally:
            bench.save_report(report, out / "history.json")
        print("Verified history", report["summary"])
    except (OSError, ValueError, KeyError, RuntimeError, session.Declined,
            subprocess.SubprocessError) as exc:
        sys.exit(f"History check failed. {exc}")


if __name__ == "__main__":
    main()
