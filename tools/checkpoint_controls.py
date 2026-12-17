#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Live rejection, actual read-set invalidation, effects and publication witnesses."""
import json
import os
from pathlib import Path
import signal
import tempfile

if __package__:
    from . import checkpoint, novatex_v2 as host, verify_checkpoint as verify
else:
    import checkpoint
    import novatex_v2 as host
    import verify_checkpoint as verify

g, v, need = verify.g, verify.v, verify.need
dep = verify.controls.dep
OPEN = b"\\documentclass{article}\n\\begin{document}\n"
END = b"\n\\end{document}\n"


class Delivery(host.Job):
    """Share V2's convergence, source transaction and publication rules."""
    def __init__(self, root, entry, output, directory, stock, env, executor=checkpoint.Executor):
        super().__init__(root, entry, output, directory/"checkpoint", env, "")
        self.runner = executor(directory, stock)

    def __enter__(self):
        self.runner.__enter__()
        return self

    def __exit__(self, *args):
        try:
            self.runner.__exit__(*args)
        finally:
            super().__exit__(*args)

    def compile(self, current, deadline):
        def execute(command, cwd, env, limit, session):
            self.runner.timeout = host.remaining(limit)
            return self.runner(command, cwd, env, Path(self.entry).stem, current)[1]
        return host.build(self.engine, self.live, self.entry, self.env, None, deadline, execute=execute)

    def deliver(self, *args, **opts):
        try:
            return super().deliver(*args, **opts)
        except BaseException:
            self.runner.close(abort=True)
            raise


def exercise(work, setup, trees, directory, key, versions, executor=checkpoint.Executor):
    live = work/"current"
    clean, stock, results = [], [], []
    env = trees.arms["B"]
    before = env.copy()
    if key == "shadow":
        lower = work/"lower"
        lower.mkdir()
        (lower/"gauge.tex").write_bytes(br"\def\marking{Lower}")
        env["TEXINPUTS"] = f".:{lower}:"
    try:
        for arm in ("clean", "stock", "test"):
            previous = {}
            appended = b""
            with executor(directory, setup["stock"]) as runner:
                for index, files in enumerate(versions):
                    if key == "dynamic":
                        env["DECK"] = ("Early", "Later")[index]
                    for name in previous.keys()-files.keys():
                        (live/name).unlink()
                    g.stage(live, files, key == "timestamp")
                    previous = files
                    if arm == "test":
                        ref, evidence = stock[index]
                        _, row = v.measure(dict(setup, executor=runner, stock=directory/"checkpoint"),
                                           trees, live, "control.tex", files, ref=ref)
                        need(row["evidence"] == evidence, "Pass evidence changed "+key)
                        samples = row["samples"]
                        for sample in samples:
                            verify.check_execution(sample)
                        if index and key in ("appears", "shadow", "timestamp", "dynamic", "writes", "lua-read"):
                            need(not samples[0]["resume"], "Reused invalidated input")
                        if key == "lua-read":
                            with g.bench.pdf_semantics.pymupdf.open(live/"control.pdf") as doc:
                                need(doc[0].get_text().split()[0] == ("North", "South")[index], "Stale PDF")
                        if key == "pages" and index:
                            need(row["pages"] == 3 and row["passes"] == 2 and samples[0]["resume"]
                                 and not samples[1]["resume"], "Cross-page failure")
                        results.append(dict(samples=samples, **v.summary(row)))
                    else:
                        proof, row = v.measure(setup, trees, live, "control.tex", files)
                        if arm == "clean":
                            clean.append(proof)
                        else:
                            dep.compare_clean(clean[index], proof)
                            stock.append((proof, row["evidence"]))
                    if key == "writes":
                        appended = dep.ledger(live, row["passes"], b"" if arm == "clean" else appended)
                        need(row["write_closes"]["audit.events"] == 2*row["passes"], "Lost append")
                    if key == "dynamic":
                        marker = ("ShoreEarly", "FieldLater")[index]
                        need("V2-current-"+marker in (live/"control.log").read_text(), "Stale callback")
                    if arm == "clean":
                        v.lab.reset(live)
                        previous = {}
            if live.exists():
                v.lab.reset(live)
        print(key, [(r["pages"], [s.get("reason", s["resume"]) for s in r["samples"]])
                    for r in results], appended.decode(), flush=True)
        return results
    finally:
        env.clear()
        env.update(before)


def risks(work, setup, trees, directory, report, executor=checkpoint.Executor):
    for project, revisions in g.corpus.risks():
        key = project["id"]
        if key in ("appears", "shadow"):
            revisions = [*revisions, revisions[0]]
        report[key] = exercise(work, setup, trees, directory, key, revisions, executor)
    files = [{"control.tex": dep.DYNAMIC, "stage.txt": b"Shore\n"},
             {"control.tex": dep.DYNAMIC.replace(b"Bright", b"Yellow").replace(b"=17", b"=19"),
              "stage.txt": b"Field\n"}]
    report["dynamic"] = exercise(work, setup, trees, directory, "dynamic", files, executor)


def failure(work, stock, env, directory, mode, executor=checkpoint.Executor):
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        root = Path(tmp)/"root"
        initial = OPEN+b"First line.\n\nLast line."+END
        files = {"paper.tex": initial}
        g.stage(root, files, False)
        with Delivery(root, "paper.tex", Path(tmp)/"published", directory, stock, env, executor) as job:
            last = job.deliver()["sha256"]
            runner = job.runner
            need(runner.points and runner.resident()["Pss"] > 0, "No holder")
            owners = [p["pid"] for p in runner.points]
            src = root/"paper.tex"
            src.write_bytes(initial.replace(b"Last", b"Next"))
            if mode in ("crash", "cancel", "timeout"):
                src.write_bytes(initial.replace(b"Last", br"\loop\iftrue\repeat"))
            elif mode == "diagnostic":
                src.write_bytes(initial.replace(b"Last", br"\MissingControl"))
            hit = []
            original = runner.unwind

            def at_boundary(depth):
                original(depth)
                if hit:
                    return
                hit.append(depth)
                if mode == "corrupt":
                    # Tamper after selection. The C child must independently
                    # reject this input before it restores any output bytes.
                    f = job.live/"paper.tex"
                    f.write_bytes(f.read_bytes().replace(b"article", b"unknown"))
                elif mode == "stale":
                    src.write_bytes(initial.replace(b"Last", b"More recent"))
                elif mode in ("cancel", "crash"):
                    signal.setitimer(signal.ITIMER_REAL, .35)

            def interrupt(*_):
                if mode == "cancel":
                    raise KeyboardInterrupt
                # Crash the process that owns the suspended stack. Its
                # descendants must not outlive it, even on a kernel without
                # CONFIG_CHECKPOINT_RESTORE's per-task children listing.
                runner.proc.kill()

            old = signal.signal(signal.SIGALRM, interrupt)
            runner.unwind = at_boundary
            try:
                job.deliver(timeout=1 if mode == "timeout" else 15)
                raise AssertionError("Published after "+mode)
            except (RuntimeError, ValueError, TimeoutError, KeyboardInterrupt) as exc:
                if mode == "cancel":
                    need(isinstance(exc, KeyboardInterrupt), "Not cancelled")
                elif mode == "timeout":
                    need(isinstance(exc, TimeoutError), "Timeout not detected")
                else:
                    reason = {"diagnostic": "paper.tex:5: Undefined control sequence",
                              "corrupt": "Worker 18944", "stale": "Input changed during build",
                              "crash": "Unexpected end of checkpoint stack"}[mode]
                    need(reason in str(exc), f"Wrong {mode} rejection {exc}")
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, old)
            need(hit and not runner.points and runner.proc is None and g.sha(job.target) == last,
                 "Failed restore published or left state")
            need(not any((Path("/proc")/str(pid)).exists() for pid in owners), "Unreaped holder")
            print(mode, "preserved after live resume", hit[0], flush=True)
            return hit[0]


def lifetime(work, setup, trees, directory, report, executor=checkpoint.Executor):
    stock = setup["stock"]
    env = trees.arms["B"]
    for mode in ("corrupt", "stale", "cancel", "timeout", "crash", "diagnostic"):
        report[mode] = failure(work, stock, env, directory, mode, executor)
    with executor(directory, stock) as runner:
        results = []
        for stem in ("inlet", "shelf", "inlet"):
            folder = work/stem
            data = {"paper.tex": OPEN + stem.encode() + END}
            _, row = v.measure(dict(setup, executor=runner, stock=directory/"checkpoint"),
                               trees, folder, "paper.tex", data)
            need(not row["samples"][0]["resume"] and
                 all(not s["resume"] or (s.get("boundary") or {}).get("initial")
                     for s in row["samples"]), "Cross-project hit")
            results.append(row["visual"])
        need(results[0] == results[-1] != results[1], "Cross-project output")
        report["isolation"] = results
        print("A/B/A separate generations", flush=True)


def package_order(work, setup, trees, directory, executor=checkpoint.Executor):
    """Change a real miss into a positive match, then reorder and remove it."""
    env = trees.arms["B"]
    original = env.copy()
    first, last = work/"front", work/"back"
    for p in first, last:
        p.mkdir()
    package = "measure-scope.sty"
    (last/package).write_bytes(br"\def\observed{Low}")
    data = {"paper.tex": br"\documentclass{article}" + b"\n" +
            br"\usepackage{measure-scope}" + b"\n" + br"\begin{document}" +
            b"\n" + br"\observed" + END}
    results = []
    baseline = work/"full"
    live = work/"live"
    try:
        with executor(directory, setup["stock"]) as runner:
            for step, expected in enumerate(("Low", "High", "High", "Low", "Low", "High", "Low")):
                if step == 1:
                    (first/package).write_bytes(br"\def\observed{High}")
                if step == 6:
                    (first/package).unlink()
                order = [last, first] if step in (3, 4) else [first, last]
                env["TEXINPUTS"] = ".:" + ":".join(map(str, order)) + ":"
                ref, old = v.measure(setup, trees, baseline, "paper.tex", data)
                _, row = v.measure(dict(setup, stock=directory/"checkpoint", executor=runner),
                                   trees, live, "paper.tex", data, ref=ref)
                sample = row["samples"][0]
                need(row["evidence"] == old["evidence"], "Incorrect package resolution")
                with g.bench.pdf_semantics.pymupdf.open(live/"paper.pdf") as doc:
                    need(doc[0].get_text().split()[0] == expected, "Stale selection")
                if step in (1, 3, 5, 6):
                    need(not sample["resume"], "Untracked order change")
                results.append([expected, sample.get("reason", sample["resume"])])
        print("package search", results, flush=True)
        return results
    finally:
        env.clear()
        env.update(original)


def recorder(work, setup, trees, directory, executor):
    folder = work/"current"
    files = {"paper.tex": OPEN+b"Line one.\nLine two.\nLine three."+END}
    seen = []
    with executor(directory, setup["stock"]) as runner:
        for action in ("initial", "recorder-changed", "new", "recorder-lost"):
            record = folder/"paper.fls"
            if action.startswith("recorder-"):
                need(runner.points, "Missing live state before recorder damage")
                if action == "recorder-changed":
                    record.write_bytes(b"INPUT ./paper.tex\n")
                else:
                    record.unlink()
            ref, old = v.measure(setup, trees, work/"complete", "paper.tex", files)
            _, row = v.measure(dict(setup, stock=directory/"checkpoint", executor=runner),
                               trees, folder, "paper.tex", files, ref=ref)
            need(old["evidence"] == row["evidence"], "Recorder recovery mismatch")
            sample = row["samples"][0]
            if action.startswith("recorder-"):
                need(not sample["resume"] and sample.get("reason") == action, "Stale recorder")
            seen.append(sample.get("reason", sample["resume"]))
    print("recorder", seen, flush=True)
    return seen


def cache_change(work, setup, trees, directory, executor):
    """Change a miss in the private writable cache between passes of one job."""
    folder = work/"cold-rejection"
    files = {"paper.tex": OPEN+b"Early.\nLast."+END}
    env = trees.arms["B"]
    marker = Path(env["TEXMFVAR"])/"test-new-cache-file"
    need(not marker.exists(), "Unexpected cache marker")
    ref, old = v.measure(setup, trees, work/"before", "paper.tex", files)
    try:
        with executor(directory, setup["stock"]) as runner:
            def run(*args):
                result = runner(*args)
                if len(runner.history) == 1:
                    need(runner.points and runner.points[0].get("initial"), "Missing initial state")
                    marker.write_bytes(b"change")
                return result
            _, row = v.measure(dict(setup, stock=directory/"checkpoint", executor=run),
                               trees, folder, "paper.tex", files, ref=ref)
            sample = row["samples"][1]
            need(not sample["resume"] and sample.get("reason") == "cache-changed" and
                 old["evidence"] == row["evidence"], "Cache invalidation failed")
            print("initialization", sample["reason"], row["bytes"], flush=True)
            return sample["reason"]
    finally:
        marker.unlink(missing_ok=True)


def run(args):
    directory = args.checkpoint.resolve()
    if args.project or args.startup:
        if __package__:
            from . import build_continuation as builder, continuation
        else:
            import build_continuation as builder
            import continuation
        executor = continuation.Startup if args.startup else continuation.Project
    else:
        builder, executor = verify.build, checkpoint.Executor
    version = builder.verify(args.twins.resolve(), directory)
    need(version["audit"], "Expected audit engine")
    out = verify.build.native.destination(args.output)
    report = dict(build=version, completed=False)
    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            if args.part in ("all", "risks"):
                risks(work, setup, trees, directory, report, executor)
            if args.part in ("all", "scope"):
                report["lookup"] = package_order(work, setup, trees, directory, executor)
                if args.project or args.startup:
                    report["recorder"] = recorder(work, setup, trees, directory, executor)
                if args.startup:
                    report["cache"] = cache_change(work, setup, trees, directory, executor)
            if args.part in ("all", "lifetime"):
                lifetime(work, setup, trees, directory, report, executor)
        report["completed"] = True
    finally:
        (out/"controls.json").write_text(json.dumps(report))


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.add_argument("--project", action="store_true")
    parser.add_argument("--startup", action="store_true")
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--part", choices=("all", "risks", "lifetime", "scope"), default="all")
    run(parser.parse_args())
