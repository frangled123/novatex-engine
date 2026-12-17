#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the installed prefix worker. Extended destructive tests use only our scratch copies."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import signal
import sys
import time

if __package__:
    from . import bench_prefix as bp, live_rss
else:
    import bench_prefix as bp
    import live_rss

st, require, native = bp.st, bp.require, bp.native
bench, daily = bp.bench, bp.daily


def equivalent(a, b):
    require(not bench.differences(a, b) and a["glyphs"] == b["glyphs"], "Wrong complete PDF")


def settle(send, seq, row, proof, dest):
    """Establish the precondition for the next fault, despite a real cost cooldown."""
    # Two pauses after expensive invalidation or three after retirement,
    # at most one reinitialisation, then a genuine same-revision response.
    for _ in range(5):
        seq += 1
        current = send(seq)
        require(current["status"] == "unverified" and current["revision"] == row["revision"],
                "Unexpected revision while checking recovery")
        decision = current["engine_session"]["decision"]
        if decision == "result":
            require(not current["calls"] and current["sha256"] == row["sha256"]
                    and native.sha(dest / current["output"]) == row["sha256"], "Invalid recovery hit")
            return seq, row
        require(len(current["calls"]) >= 2 and current["decision"] == "cold"
                and (decision, current["reason"]) in (("fallback", "setup-cooldown"), ("prepare", "cold")),
                "Unexpected recovery path")
        print(seq, "recovery", decision, current["reason"], flush=True)
        equivalent(proof, daily.check_pdf(dest / current["output"]))
        row = current
    raise RuntimeError("Session did not recover after the cooldown")


def private_engine(pid, binary):
    children = live_rss.children(pid)
    if children is None:
        children = live_rss.parents().get(pid, [])
    child, = children
    require(live_rss.status(child)[0] == pid and (Path("/proc") / str(child) / "exe").samefile(binary),
            "Expected our private engine")
    return child


def crash(pid, binary):
    os.kill(private_engine(pid, binary), signal.SIGKILL)
    time.sleep(.1)


def during_child(send, seq, binary, interrupt):
    """Inject one fault during the private worker's actual typesetting pass."""
    parent = private_engine(send.pid, binary)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(send, seq)
        deadline = time.monotonic() + 30
        while not pending.done() and time.monotonic() < deadline:
            if live_rss.parents().get(parent):
                child = private_engine(parent, binary)
                require(live_rss.status(parent)[0] == send.pid, "Worker parent changed")
                interrupt(child)
                return pending.result(timeout=210)
            time.sleep(.01)
    raise RuntimeError("No live replay child observed")


def exercise(base, program, engine, reference, extended):
    source, dest = base / "project", base / "output"
    entry, leaf = source / "ledger.tex", "data/echo.tex"
    cancel = base / "cancel"
    switches = ["--engine-session", engine, "--parallel-lookups", "--overlap-checks", "--cancel-file", cancel]
    original = bp.change(st.echo(20), "main.tex", r"\label{method}", r"\label{method}走廊甲。")
    st.stage(source, original, entry.name)
    side = dest / ".novatex"
    with st.editor(program, entry, dest, switches=switches) as send:
        seq = 0
        next_edit = "prepare"

        def request(files, decision, calls=None, *, reason=None, compare=False):
            nonlocal seq, next_edit
            seq += 1
            stamp = entry.stat()
            st.stage(source, files, entry.name)
            os.utime(entry, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            row = send(seq)
            require(row["status"] == "unverified", row.get("error", "No preview"))
            status = row["engine_session"]
            print(seq, status, len(row["calls"]), row.get("evidence_issue", "-"), flush=True)
            require(status["decision"] == decision and (calls is None or len(row["calls"]) == calls)
                    and (reason is None or row["reason"] == reason), "Unexpected worker path")
            if decision in ("prepare", "hit", "result"):
                require(row["lookup_groups"] == 3, "Expected three complete search probes")
            require(all((source / (entry.name if k == "main.tex" else k)).read_bytes() == v
                        for k, v in files.items()), "Source modified")
            require(not (dest / "ledger.pdf").exists(), "Draft published as final")
            proof = daily.check_pdf(dest / row["output"])
            if extended and seq > 5 and decision != "fallback":
                seq, last = settle(send, seq, row, proof, dest)
                next_edit = "prepare" if last["engine_session"].get("retired") else "hit"
            if compare:
                folder = base / ("clean-" + str(seq))
                st.stage(folder, files)
                bench.compile_project(reference, folder, {})
                equivalent(proof, daily.check_pdf(folder / "main.pdf"))
                aux, = side.rglob("ledger.aux")
                require(aux.read_bytes() == (folder / "main.aux").read_bytes(), "Wrong auxiliary")
            return proof

        first = request(original, "prepare", 2)
        equivalent(first, request(original, "result", 0))
        # An equal-length change in the very first body line, with mtime restored.
        main = bp.change(original, "main.tex", "走廊甲。", "走廊乙。")
        amended = request(main, "hit", 1)
        require(first["glyphs"][0] != amended["glyphs"][0], "Buffered old first line")
        both = {**main, leaf: st.echo(21)[leaf]}
        second = request(both, "hit", 1, compare=True)
        require(amended["glyphs"][1] != second["glyphs"][1], "Stale external file")
        equivalent(first, request(original, "hit", 1))
        print("Verified installed inline prefix, main edit, nested edit, clean PDF and undo", flush=True)
        print("Verified three search groups with the installed CLI", flush=True)
        if extended:
            crash(send.pid, engine / "bin/novatex")
            request(main, "prepare", 2, reason="engine-exit")
            heading = bp.change(main, "main.tex", "用回声测量距离", "用回声估算距离")
            request(heading, "hit", 2, compare=True)
            long = {**main, leaf: "新增一页。\\newpage\n".encode() + original[leaf]}
            moved = request(long, next_edit, 2, compare=True)
            require(len(moved["pages"]) == 3 and moved["glyphs"][0] != amended["glyphs"][0],
                    "Page reference did not propagate")
            equivalent(amended, request(main, next_edit, 2, compare=True))
            equivalent(moved, request(long, next_edit, 2, compare=True))
            request(original, next_edit, 2, compare=True)
            extra = r"\input{data/note.tex}"
            read = r"\input{data/echo.tex}"
            more = {**bp.change(original, "main.tex", read, extra + "\n" + read),
                    "data/note.tex": "再测一次。".encode()}
            reordered = bp.change(more, "main.tex", extra + "\n" + read, read + "\n" + extra)
            for files in (more, reordered, original):
                request(files, "prepare", reason="input-order-changed", compare=True)
            prefixed = {**original, "main.tex": b"% comment\n" + original["main.tex"]}
            request(prefixed, "prepare", reason="prefix-changed")
            aux, = side.rglob("ledger.aux")
            aux.write_bytes(br"\badaux")
            equivalent(first, request(prefixed, "prepare", reason="private-state-changed"))
            target = side / "preview.pdf"
            target.write_bytes(b"broken")
            equivalent(first, request(prefixed, "prepare", reason="draft-changed"))
            # Same bytes and name, different inode. Only the native parent
            # knows which open description it would hand to its next child.
            aux, = side.rglob("ledger.aux")
            swap = aux.with_suffix(".swap")
            swap.write_bytes(aux.read_bytes())
            os.replace(swap, aux)
            changed = {**prefixed, leaf: both[leaf]}
            request(changed, "fallback", 3, reason="engine-rejected")
            equivalent(first, request(original, "prepare", 2))
            last = native.sha(target)
            require(send(seq)["status"] == "failed", "Stale request accepted")
            cancel.touch()
            require("cancelled" in send(seq+1)["error"], "Missed cancellation")
            cancel.unlink()
            seq += 1
            require(native.sha(target) == last, "Replaced a good preview")
            equivalent(first, request(original, "prepare", 2))
            binary = engine / "bin/novatex"
            st.stage(source, main, entry.name)
            seq += 1
            row = during_child(send, seq, binary, lambda child: os.kill(child, signal.SIGKILL))
            require(row["status"] == "unverified" and row["reason"] == "engine-rejected"
                    and row["engine_session"]["reason"] == "child-error" and row["discarded_calls"] == 1
                    and len(row["calls"]) == 3, "Child failure did not discard and retry")
            equivalent(amended, daily.check_pdf(target))
            equivalent(first, request(original, "prepare", 2))
            last = native.sha(target)
            st.stage(source, main, entry.name)

            def replace_entry(_):
                stamp = entry.stat()
                replacement = base / "replacement"
                replacement.write_bytes(original["main.tex"])
                os.utime(replacement, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
                os.replace(replacement, entry)

            seq += 1
            row = during_child(send, seq, binary, replace_entry)
            require(row["status"] == "failed" and "Source revision changed" in row["error"]
                    and native.sha(target) == last, "Concurrent revision published")
            print("Verified child death and same-name replacement during replay", flush=True)
            print("Verified crash, page feedback, reorder, retirement, stale request and cancellation", flush=True)
    require(not list(side.glob("edit-*")) and not (dest / ".busy").exists(), "Leaked private state")


def run(args):
    require(sys.platform == "linux", "Linux prefix experiment only")
    base = native.destination(args.output)
    twins, engine = args.twins.resolve(), args.engine.resolve()
    launchers, _, record = bp.session.engines(twins, engine)
    bench.ENV.update(record["inline"]["settings"])
    bench.ENV.update(bp.tool_env(base, "original", launchers["reference"]))
    prefix = base / "install"
    daily.package_preview.manage("install", prefix)
    program = prefix / daily.package_preview.PROGRAM
    exercise(base, program, engine, launchers["reference"], args.faults)
    if args.faults:
        st.faults(base, program, switches=["--engine-session", engine, "--parallel-lookups"])
    daily.package_preview.manage("uninstall", prefix)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    cli.add_argument("--engine", type=Path, default=native.ROOT / "out/session")
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--faults", action="store_true")
    run(cli.parse_args())
