#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Same-process-launch policy, separate fresh TeX processes. Private Linux study."""

import argparse
import ctypes
import json
import os
from pathlib import Path
import re
import select
import shutil
import struct
import subprocess
import sys
import tempfile

if __package__:
    from . import review_general as g, review_lua_startup as old
    from . import texmf_trees as tree, texmf_results as stats
else:
    import review_general as g
    import review_lua_startup as old
    import texmf_trees as tree
    import texmf_results as stats

need, clock = tree.need, tree.clock
digest = tree.lua_trace.digest
FONT = re.compile(r"<([^<>]+\.(?:otf|ttf|ttc|pfb))>")


def execute(command, folder, env, stem, *, pass_fds=(), timeout=240):
    """Use wait4 for an individual child's high-water RSS, with no RSS polling."""
    lib = ctypes.CDLL(None, use_errno=True)
    fd = lib.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    need(fd >= 0, "inotify unavailable")
    try:
        need(lib.inotify_add_watch(fd, os.fsencode(folder), 8) >= 0, "Cannot watch close")
        with tempfile.TemporaryFile(dir=env["TMPDIR"]) as stream:
            started = clock()
            with subprocess.Popen(command, cwd=folder, env=env, stdin=subprocess.DEVNULL,
                                  stdout=stream, stderr=subprocess.STDOUT, pass_fds=pass_fds) as p:
                pidfd = os.pidfd_open(p.pid)
                last = None
                try:
                    while True:
                        remaining = timeout - (clock()-started)/1e9
                        need(remaining > 0, "TeX timeout")
                        ready = select.select([pidfd, fd], [], [], remaining)[0]
                        if pidfd in ready:
                            break
                        if fd in ready:
                            buf = os.read(fd, 65536)
                            pos = 0
                            while pos < len(buf):
                                _, mask, _, size = struct.unpack_from("iIII", buf, pos)
                                pos += 16
                                need(not mask & 0x4000, "Lost notification")
                                if buf[pos:pos+size].rstrip(b"\0") == os.fsencode(stem+".pdf"):
                                    last = clock()
                                pos += size
                    _, status, usage = os.wait4(p.pid, 0)
                    end = clock()
                    p.returncode = os.waitstatus_to_exitcode(status)
                except BaseException:
                    p.kill()
                    raise
                finally:
                    os.close(pidfd)
            stream.seek(0)
            raw = stream.read()
            if p.returncode:
                raise RuntimeError(raw[-1200:].decode(errors="replace"))
        sample = dict(ns=end-started, rss=usage.ru_maxrss, tail=end-last if last else None,
                      cpu_us=round(1e6*(usage.ru_utime + usage.ru_stime)))
        return sample, raw, end
    finally:
        os.close(fd)


def read_order(trees, mode, folder, fls, log):
    """Resolve every input in order. Relocate only a hash-checked distribution file."""
    records = [line[6:] for line in fls.decode().splitlines() if line.startswith("INPUT ")]
    fonts = FONT.findall(log.decode(errors="replace").replace("\n", ""))
    external, sequence, borrowed = [], [], 0
    checked = {}
    for source, names in (("input", records), ("font", fonts)):
        for name in names:
            path = Path(os.path.abspath(folder / name))
            if path.is_relative_to(folder):
                sequence.append((source, "project", str(path.relative_to(folder))))
                continue
            if path not in checked:
                checked[path] = trees.identity(path, mode)
            key, original = checked[path]
            borrowed += int(original)
            external.append((source, key))
            sequence.append((source, key))
    return [digest(external), digest(sequence), len(external), len(fonts), borrowed]


def trial(setup, trees, folder, project, files, row, ref=None, diagnostic=None):
    mode, entry = row["mode"], project["entry"]
    env = trees.arms[mode]
    exe = setup["stock"]
    if diagnostic:
        exe, extra = diagnostic
        env = dict(env, NOVATEX_LUA_TRACE="1", **extra)
    stem = Path(entry).stem
    publication = setup.get("publication")
    staged = clock() if publication else 0
    g.stage(folder, files, False)
    staging = clock()-staged if publication else 0
    buffers = []
    samples = row["samples"] = []

    def invoke(cmd):
        command = [cmd[0], "--progname=lualatex", "--fmt=lualatex", *cmd[1:]]
        session = setup.get("session")
        if setup.get("executor") is not None:
            sample, raw, exit_ns = setup["executor"](command, folder, env, stem, files)
        elif session is None:
            sample, raw, exit_ns = execute(command, folder, env, stem)
        else:
            try:
                cfg, fds = session.begin(env)
                sample, raw, exit_ns = execute(command, folder, cfg, stem, pass_fds=fds)
                session.finish()
                exit_ns = clock()
            except BaseException:
                session.close()
                raise
        samples.append(sample)
        fls = (folder/(stem+".fls")).read_bytes()
        log = (folder/(stem+".log")).read_bytes()
        buffers.append((fls, log, raw, exit_ns, clock()-exit_ns))
        return raw

    with g.writes(folder, row):
        start = clock()
        g.original(exe, folder, entry, "ordinary", row, invoke, control=False)
        if publication:
            # V2 includes final convergence, validation, publication and staging.
            # Exclude only copies of per-pass audit evidence, as in the earlier study.
            publication(folder/(stem+".pdf"))
            row["ns"] = staging + clock() - start - sum(b[4] for b in buffers)
        else:
            row["ns"] = buffers[-1][3] - start - sum(b[4] for b in buffers[:-1])
    need(row["ns"] >= sum(s["ns"] for s in samples), "Process accounting")
    for s, (fls, log, raw, _, _) in zip(samples, buffers):
        inputs = tree.lua_trace.inputs(fls, folder)
        need(digest(inputs) == setup["inputs"], "Different startup distribution")
        s["order"] = read_order(trees, mode, folder, fls, log)
        if diagnostic:
            from_trace = setup["decode"](raw, inputs)
            s["trace"] = from_trace
        else:
            need(not any(tag in raw for tag in (b"NV14 ", b"NV15 ", b"NV16 ", b"NV17 ", b"NV2 ")),
                 "Instrumented process")
            need(b"NovaTeX format fallback" not in raw and b"NovaTeX LPeg fallback" not in raw
                 and b"NovaTeX V2 fallback" not in raw,
                 "Unexpected fallback")
    g.recorded(folder, stem, files, setup["format"], row)
    # Preserve the #63 raw inventory as well. For comparison, canonicalise
    # only the three private roots. System files require the same full identity.
    row["raw_resources"] = row["resources"]
    row["resources"] = samples[-1]["order"][0]
    row["outputs"] = g.output_counts(row, stem+".pdf")
    proof = g.inspect(folder/(stem+".pdf"), row, ref, "ordinary", exact=setup.get("exact", False))
    need(not row.get("differences"), f"Wrong delivery {row.get('differences')}")
    return proof


def schedule(project, versions, directory, setup, trees, item, plan, batch):
    blocked = set(item.setdefault("blocked", []))
    refs = []
    orders = {}
    grid = []
    rows = item.setdefault("rows", [])
    live = directory/"project"
    for label, modes in [("control", ["warm", "clean", "edit"]), *enumerate(plan)]:
        if label != "control":
            grid.append({})
        for arm in modes:
            base = label == "control"
            mode = "A" if base else arm
            if "clean" in blocked or mode in blocked:
                continue
            for i in ([int(arm == "edit")] if base else [0, 1]):
                step, files = versions[i]
                row = dict(mode=mode, batch=batch, block=label, role=arm, revision=step["sha256"])
                rows.append(row)
                try:
                    evidence = trial(setup, trees, live, project, files, row, None if base else refs[i])
                    if arm == "warm":
                        initial = evidence
                    elif base:
                        if not i:
                            g.check_warmup(initial, evidence)
                            clean_visual = row["visual"]
                        else:
                            need(clean_visual != row["visual"], "Invisible edit")
                        refs.append(evidence)
                    else:
                        seq = [s["order"][:4] for s in row["samples"]]
                        need(orders.setdefault(i, seq) == seq, "Per-pass selection or order drift")
                        grid[-1].setdefault(mode, []).append(row["ns"])
                    row["outcome"] = "ok"
                except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
                    row.update(outcome="failed", reason=str(exc)[-900:])
                    blocked.add("clean" if base or mode == "A" else mode)
                    if not base:
                        grid[-1].pop(mode, None)
                print(project["id"], batch, label, arm, i, row["outcome"],
                      round(row.get("ns", 0)/1e6), row.get("reason", "")[-125:], flush=True)
                if row["outcome"] != "ok":
                    break
            # Every arm starts at the very same absolute path, in a fresh directory.
            if live.exists():
                live.rename(directory/f"done-{len(rows)}")
    item["blocked"] = sorted(blocked)
    return grid


def runtime(args, work):
    twins = args.twins.resolve()
    settings, stamp = old.verify(twins, args.probe.resolve())
    fixed = json.loads((g.corpus.PLAN.parent/"lua-startup.json").read_text())["hashes"]
    need(all(fixed[k] == h for k, h in stamp.items()), "Not the #64 binaries")
    env = g.base.local_env(work, settings)
    # All launches share the same already populated copy, isolated from other runs.
    cache = work/"cache"
    shutil.copytree(twins/"cache", cache, dirs_exist_ok=True)
    env.update(TEXMFVAR=str(cache), TEXMFCACHE=str(cache), XDG_CACHE_HOME=str(cache))
    return env, dict(stock=twins/"bin/luahbtex", inputs=fixed["inputs"], format=stamp["format"])


def layout(trees):
    paths = {k: tree.listing(e, trees.work) for k, e in trees.arms.items()}
    need(paths["A"] == paths["A2"], "Control configuration")
    for k in ("R", "B"):
        expected = paths["A"]
        for src, dst in zip(trees.original, trees.mirrors):
            expected = [p.replace(str(src), ("!!" if k == "B" else "")+str(dst)) for p in expected]
        need(paths[k] == expected, "Lookup order drift")
    need(all(v[0] == "." for v in paths.values()), "Project is not first")
    return {k: [len(v), sum(p.startswith("!!") for p in v)] for k, v in paths.items()}


def main(args):
    need(sys.platform == "linux" and os.getuid() != 0, "Unprivileged Linux only")
    output = g.bp.native.destination(args.output)
    report = dict(plan=g.corpus.PIN, tree=tree.TREE, results={}, finished=False)
    saved = g.bench.ENV.copy()
    try:
        with tempfile.TemporaryDirectory(dir=output) as tmp:
            work = Path(tmp)
            env, setup = runtime(args, work)
            g.bench.ENV.clear()
            g.bench.ENV.update(env)
            trees = tree.Trees(env, work)
            report.update(cost=trees.cost, paths=layout(trees))
            bare = trees.arms["bare"]
            found = subprocess.run(["kpsewhich", "--progname=lualatex", "--engine=luahbtex",
                                    "luaotfload-main.lua"], env=bare, cwd=work, capture_output=True)
            need(found.returncode == 1 and not found.stdout, "Reassess bare distribution")
            report["bare"] = "missing-luaotfload-main"
            print("Layout", report["paths"], trees.cost, flush=True)
            projects = g.corpus.register()["projects"]
            for batch in (0, 1):
                groups = []
                for index, project in enumerate(projects):
                    item = report["results"].setdefault(project["id"], {})
                    if "clean" in item.get("blocked", []):
                        continue
                    versions = g.corpus.histories(project, args.docs, args.dist)[:2]
                    with tempfile.TemporaryDirectory(dir=work) as d:
                        groups.append(schedule(project, versions, Path(d), setup, trees, item,
                                               stats.orders(batch)[index], batch))
                    (output/"report.json").write_text(json.dumps(report))
                if not batch:
                    mismatch = any("B" in p["blocked"] for p in report["results"].values())
                    repeat, report["screen"] = stats.screen(groups, mismatch)
                    print("Screen", report["screen"], flush=True)
                    if not repeat:
                        break
            trees.finish()
            report["finished"] = True
    finally:
        g.bench.ENV.clear()
        g.bench.ENV.update(saved)
        (output/"report.json").write_text(json.dumps(report))


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    for item in ("twins", "probe", "docs", "dist", "output"):
        parser.add_argument("--"+item, type=Path, required=True)
    return parser.parse_args()


if __name__ == "__main__":
    main(arguments())
