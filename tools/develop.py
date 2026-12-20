#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Verified development preview for trusted, self-contained LuaLaTeX projects."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import time

if __package__:
    from . import bench, novatex_cli as cli
else:
    import bench
    import novatex_cli as cli

ERRORS = (OSError, ValueError, RuntimeError, subprocess.SubprocessError, cli.ParseError)
PROFILE_ERRORS = ERRORS + (ImportError, KeyError, TypeError, AttributeError)
check = cli.check


def supported():
    return (sys.platform == "linux" and platform.machine() == "x86_64" and
            os.getuid() != 0 and hasattr(os, "pidfd_open") and Path("/proc/self/fdinfo").is_dir())


def inputs(root, entry):
    snapshot = cli.snapshot(root, entry.stem)
    check(Path(entry.name) in snapshot, "Entry absent from revision")
    return snapshot


def dispatch(sample):
    mode = "stock" if not sample["candidate"] else "complete"
    if sample["resume"]:
        mode = "initial" if (sample["boundary"] or {}).get("initial") else "body"
    return dict(path=mode, reason=sample.get("reason") or sample.get("retired"),
                prediction=sample.get("cause"), ms=round(sample["ns"]/1e6, 3),
                guard_ms=round(sample["guard"]/1e6, 3))


class Preview:
    """One entry per process. Never deserialize a checkpoint or reuse a PDF."""
    def __init__(self, args, root, output):
        self.args, self.root, self.output = args, root, output
        self.stack, self.names = ExitStack(), None

    def drop(self):
        self.names = None
        self.stack.close()

    def start(self, names):
        check(supported(), "Native checkpoint profile unavailable on this host")
        # Path lookup can itself fail. Keep it inside the per-request fallback boundary.
        args = self.args
        args.profile, args.twins, args.probe = (p.resolve(strict=True) for p in (args.profile, args.twins, args.probe))
        if __package__:
            from . import preview_engine as engine
        else:
            import preview_engine as engine
        self.engine = engine
        self.v = engine.verify25.v
        self.version = engine.verify(self.args.twins, self.args.profile)
        if self.names == names:
            return
        self.drop()
        self.work, self.setup, self.trees = self.stack.enter_context(self.v.lab.lab(self.args, self.output))
        check(cli.digest(self.setup["stock"]) == engine.STOCK and
              self.setup["format"] == self.version["inputs"]["format"], "Different TeX installation")
        env = self.trees.arms["B"]
        check((env.get("SOURCE_DATE_EPOCH"), env.get("FORCE_SOURCE_DATE"), env.get("TZ")) ==
              ("1735689600", "1", "UTC"), "Missing deterministic profile clock")
        # Keep the unproven windowed monitor in the paired trials only.
        self.session = self.stack.enter_context(engine.adaptive25.Bounded(self.args.profile, self.setup["stock"]))
        self.names = names

    def native(self, snapshot, deadline):
        entry = self.args.entry.name
        stem = self.args.entry.stem
        check(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*\.tex", entry), "Unsupported native entry name")
        self.start(set(snapshot))
        files = {p.as_posix(): (self.root/p).read_bytes() for p in snapshot}
        check(all(hashlib.sha256(files[p.as_posix()]).hexdigest() == h for p, h in snapshot.items()),
              "Source changed while staging")

        def execute(cmd, folder, env, job, sources):
            cli.check_request(deadline, self.args.cancel_file)
            left = deadline-time.monotonic()
            if folder == self.work/"candidate":
                self.session.timeout = left
                return self.session(cmd, folder, env, job, sources)
            return self.v.study.execute(cmd, folder, env, job, timeout=left)

        cfg = dict(self.setup, executor=execute)
        clean = self.work/"clean"
        ref, original = self.v.measure(cfg, self.trees, clean, entry, files)
        self.v.lab.reset(clean)
        _, stock = self.v.measure(cfg, self.trees, self.work/"retained", entry, files, ref=ref)
        current = self.work/"candidate"
        cfg["stock"] = self.args.profile/"checkpoint"
        _, row = self.v.measure(cfg, self.trees, current, entry, files, ref=ref)
        self.session.history.clear()
        check(row["passes"] == stock["passes"] and row["evidence"] == stock["evidence"],
              "Retained read, write or convergence mismatch")
        for folder, item in ((current, row), (self.work/"retained", stock)):
            log = (folder/(stem+".log")).read_text(errors="replace")
            check(not re.search(r"Please .*run Biber|No file .+\.bbl", log, re.I),
                  "Bibliography preprocessing required")
            check(all(cli.digest(folder/p) == h for p, h in item["generated"].items()),
                  "Generated output changed")
        self.trees.finish()
        check(self.engine.verify(self.args.twins, self.args.profile) == self.version and
              cli.digest(self.setup["stock"]) == self.engine.STOCK, "Engine changed")
        pdf = current/(stem+".pdf")
        check(not pdf.is_symlink() and cli.digest(pdf) == row["pdf_sha256"], "PDF changed")
        note = dict(mode="development", policy="ABauto25", verified=True, status="verified", revision=row["revision"],
                    output=pdf.name, pages=row["pages"], sha256=row["pdf_sha256"], bytes=row["bytes"],
                    reference=self.engine.STOCK, candidate=self.engine.BINARY, epoch=1735689600,
                    clean_passes=original["passes"], retained_passes=stock["passes"],
                    passes=[dispatch(s) for s in row["samples"]], evidence=row["evidence"],
                    warnings=row["warnings"])
        check(inputs(self.root, self.args.entry) == snapshot, "Source revision changed")
        cli.check_request(deadline, self.args.cancel_file)
        os.replace(pdf, self.output/pdf.name)
        return note

    def build(self):
        args = self.args
        deadline = time.monotonic()+args.timeout
        cli.check_request(deadline, args.cancel_file)
        why = None
        snapshot = inputs(self.root, args.entry)
        if args.profile:
            try:
                return self.native(snapshot, deadline)
            except PROFILE_ERRORS as exc:
                self.drop()
                why = f"{type(exc).__name__}: {exc}"[-1400:]
                print("Full LuaLaTeX fallback", why, file=sys.stderr, flush=True)
                check(inputs(self.root, args.entry) == snapshot, "Source revision changed")
        # The installed CLI probes and publishes in the ambient TeX environment.
        # Restore the lab clock even when a broken document raises during fallback.
        cli.check_request(deadline, args.cancel_file)
        previous = bench.ENV.copy()
        try:
            runtime = cli.check_runtime(bench)
            cli.check_request(deadline, args.cancel_file)
            options = argparse.Namespace(**vars(args))
            options.timeout = deadline-time.monotonic()
            result = cli.compile_entry(bench, options, runtime, self.root, self.output, expected_sources=snapshot)
        finally:
            bench.ENV.clear()
            bench.ENV.update(previous)
        if why:
            result.update(mode="full-fallback", reason=why)
        return result


def serve(args, lines):
    last = 0
    with cli.destination(args) as (root, output):
        preview = Preview(args, root, output)
        try:
            for line in lines:
                start = time.monotonic()
                seq = None
                try:
                    seq = json.loads(line)
                    check(type(seq) is int and seq > last, "Expected a newer positive request number")
                    last = seq
                    note = preview.build()
                except ERRORS as exc:
                    preview.drop()
                    note = dict(status="failed", verified=False, error=str(exc)[-1400:])
                note.update(seq=seq, request_ms=round((time.monotonic()-start)*1000, 3))
                print(json.dumps(note), flush=True)
                if not args.session and not note["verified"]:
                    return 1
        finally:
            preview.drop()
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("entry", type=Path)
    p.add_argument("--output", type=Path, required=True)
    opt = p.add_mutually_exclusive_group()
    opt.add_argument("--full", action="store_true", help="only system LuaLaTeX (default)")
    opt.add_argument("--profile", type=Path, help="reviewed ordinary engine directory for this trusted project")
    p.add_argument("--twins", type=Path, default=Path("out/twins"))
    p.add_argument("--probe", type=Path, default=Path("out/trace"))
    p.add_argument("--session", action="store_true", help="read increasing positive request numbers on stdin")
    p.add_argument("--cancel-file", type=Path)
    p.add_argument("--timeout", type=int, default=240)
    p.set_defaults(preview=False, native=False, candidate=None, overlap_checks=False)
    args = p.parse_args()
    if args.entry.suffix != ".tex" or args.timeout <= 0:
        p.error("Expected a .tex entry and a positive timeout")
    return serve(args, sys.stdin if args.session else ["1"])


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ERRORS as error:
        sys.exit(str(error))
