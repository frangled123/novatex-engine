#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Separate explanatory runs. Do not use the resulting executable for comparisons."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

if __package__:
    from . import build_lua_trace as build, review_texmf as study
else:
    import build_lua_trace as build
    import review_texmf as study

tree, g, need = study.tree, study.g, study.need
DB = "8b083b692b2441d6ab247f6680d0e7971ccf1072796f3f97cb189b6dcb2d4504"
# One additional private libkpathsea. Account database setup before Lua runs,
# then classify directory attempts only during the existing #64 interval.
COMMON = br"""
#include <errno.h>
#include <time.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
static int root_of(const char *path) {
    const char *names[] = {"NV15_ONE", "NV15_TWO", "NV15_THREE"};
    int i;
    for (i = 0; i < 3; ++i) {
        const char *name = getenv(names[i]);
        if (name && !strncmp(path, name, strlen(name)) && path[strlen(name)] == '/') return i;
    }
    return 3;
}
"""
TIMER = br"""
static unsigned long long stamp(void) {
    struct timespec t;
    int saved = errno;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    errno = saved;
    return (unsigned long long)t.tv_sec * 1000000000ULL + t.tv_nsec;
}
"""
DIRECTORIES = br"""
static int origin;
static unsigned long exact_attempts[4], folded_attempts[4];
static void __attribute__((destructor)) report_dirs(void) {
    int i;
    for (i=0; i<4; ++i)
        fprintf(stderr, "\nNV15 dirs %d %lu %lu\n", i, exact_attempts[i], folded_attempts[i]);
}
"""


def instrument(source, name):
    if name == "db":
        need(build.native.sha(source) == DB, "Changed database implementation")
        lines = source.read_bytes().splitlines(keepends=True)
        lines[89] += b"unsigned long long start = stamp();\n"
        lines[188] += (br'fprintf(stderr, "\nNV15 db %d %llu %u\n", root_of(db_filename), '
                       b'stamp()-start, file_count);\n')
        lines[392] += b"unsigned long long start = stamp();\n"
        lines[497] += br'fprintf(stderr, "\nNV15 init %llu\n", stamp()-start);' + b"\n"
        return COMMON+TIMER+b"".join(lines)
    text = build.instrument(source, name)
    for suffix, addition in ((b"nv14_path(4);", b"origin = root_of(dir);"),
                             (b"nv14_path(3);", b"exact_attempts[origin]++;"),
                             (b"nv14_dir(this_dir_name);", b"folded_attempts[origin]++;")):
        need(text.count(suffix) == 1, "Different #64 hook")
        text = text.replace(suffix, b"{ "+addition+b" "+suffix+b" }")
    return COMMON+DIRECTORIES+text


def executable(args, work, env):
    ref = args.twins.resolve()/"reference"
    dest = work/"instrument"
    dest.mkdir()
    cwd = ref/"texk/kpathsea"
    archive = dest/"libkpathsea.a"
    shutil.copyfile(cwd/".libs/libkpathsea.a", archive)
    for name in ("db", "pathsearch"):
        src = f"../../../source/texk/kpathsea/{name}.c"
        obj = dest/f"libkpathsea_la-{name}.o"
        body = instrument(cwd/src, name)
        subprocess.run(["gcc", "-DHAVE_CONFIG_H", "-I.", "-I../../../source/texk/kpathsea",
                        "-I./..", "-I../../../source/texk/kpathsea/..", "-DMAKE_KPSE_DLL",
                        "-Wimplicit", "-Wreturn-type", "-O2", "-include", build.HEADER,
                        "-x", "c", "-c", "-", "-o", obj], cwd=cwd, input=body, check=True, env=env)
        subprocess.run(["ar", "rcs", archive, obj], check=True, env=env)
    copies = {p.name: p.resolve() for p in args.probe.glob("*.a")}
    records = (ref/"build.log").read_text(errors="replace").splitlines()
    target = dest/"explain"
    build.link(records, ref/"texk/web2c", target, copies)
    need(build.native.sha(target) == build.native.sha(args.probe/"diagnostic"), "Changed #64 archives")
    copies[archive.name] = archive
    build.link(records, ref/"texk/web2c", target, copies)
    return target


def decode(raw, inputs):
    result = tree.lua_trace.account(raw, inputs)
    dirs, databases, init = [], [], []
    for row in raw.splitlines():
        if not row.startswith(b"NV15 "):
            continue
        _, kind, *numbers = row.split()
        values = list(map(int, numbers))
        {b"db": databases, b"init": init, b"dirs": dirs}[kind].append(values)
    need([r[0] for r in dirs] == list(range(4)) and len(init) == 1 and databases, "Incomplete trace")
    need(sum(row[1] for row in dirs) == result["paths"][1] and
         sum(row[2] for row in dirs) == sum(result["paths"][2:4]), "Unattributed directory calls")
    need(sum(row[1] for row in databases) <= init[0][0], "Overlapping database loads")
    result.update(dirs=dirs, db=databases, init=init[0][0])
    return result


def controls(work, setup, env):
    """Exercise mutable and static roots independently. Never index the project."""
    base, project = work/"toy", work/"mutable"
    tex = base/"tex/luatex"
    (tex/"nvprobe").mkdir(parents=True)
    project.mkdir()
    (tex/"CaseDemo.lua").write_text("return 1")
    (tex/"nvshadow.lua").write_text("return 2")
    (tex/"nvprobe.lua").write_text("return 3")
    (tex/"nvprobe/lua.lua").write_text("return 4")
    (project/"nvshadow.lua").write_text("return 5")
    tree.index([base], work, env)
    arms = tree.configure(env, work, [base], base)
    result = {}

    def observe(key, name):
        actual = []
        for mode in ("R", "B"):
            q = subprocess.run(["kpsewhich", "--progname=lualatex", "--engine=luahbtex",
                                "--format=lua", name], env=arms[mode], cwd=project, capture_output=True,
                               text=True, timeout=30)
            if q.returncode == 1 and not q.stdout:
                actual.append("missing")
                continue
            path = (project/q.stdout.strip()).resolve()
            need(not q.returncode and path.is_file(), "Lookup failed")
            need(path.is_relative_to(project) or path.is_relative_to(base), "External toy resource")
            actual.append("project" if path.is_relative_to(project) else "tree")
        result[key] = actual

    observe("case", "casedemo.lua")
    observe("exact", "CaseDemo.lua")
    observe("shadow", "nvshadow.lua")
    observe("missing", "nvnew.lua")
    (project/"nvnew.lua").write_text("return 6")
    observe("created", "nvnew.lua")
    (tex/"nvlate.lua").write_text("return 7")
    observe("stale", "nvlate.lua")
    tree.index([base], work, env)
    observe("refreshed", "nvlate.lua")
    # Direct LuaHBTeX require, without luaotfload or a fixture-specific loader.
    (project/"path.tex").write_text(r'\catcode123=1 \catcode125=2 '
                                    r'\directlua{assert(require("nvprobe.lua")==4);'
                                    r'assert(require("nvshadow")==5)}\end')
    for mode in ("R", "B"):
        proc = subprocess.run([setup["stock"], "--ini", "--progname=lualatex", "--no-shell-escape",
                               "--nosocket", "-halt-on-error", "-interaction=nonstopmode", "path.tex"],
                              env=arms[mode], cwd=project, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, timeout=60)
        need(proc.returncode == 0, proc.stdout[-1000:].decode(errors="replace"))
    result["require"] = ["slash+project"]*2
    return result


def run(args):
    need(sys.platform == "linux" and os.getuid() != 0, "Linux only")
    output = build.native.destination(args.output)
    saved = g.bench.ENV.copy()
    result = {"rows": [], "finished": False}
    try:
        with tempfile.TemporaryDirectory(dir=output) as tmp:
            work = Path(tmp)
            env, setup = study.runtime(args, work)
            g.bench.ENV.clear()
            g.bench.ENV.update(env)
            setup["decode"] = decode
            result["controls"] = controls(work, setup, env)
            print(result["controls"], flush=True)
            exe = executable(args, work, env)
            trees = tree.Trees(env, work)
            result["paths"] = study.layout(trees)
            for p in g.corpus.register()["projects"]:
                if p["id"] not in ("lamport", "region"):
                    continue
                files = g.corpus.histories(p, args.docs, args.dist)[0][1]
                ref = study.trial(setup, trees, work/(p["id"]+"-clean"), p, files, {"mode": "A"})
                modes = ("A", "R", "B", "C")
                for mode in modes if p["id"] == "lamport" else reversed(modes):
                    roots = dict(A=trees.original, R=trees.mirrors, B=trees.mirrors, C=[trees.bundle])[mode]
                    extra = dict(zip(("NV15_ONE", "NV15_TWO", "NV15_THREE"), map(str, roots)))
                    row = dict(id=p["id"], mode=mode)
                    result["rows"].append(row)
                    study.trial(setup, trees, work/(p["id"]+mode), p, files, row, ref, (exe, extra))
                    print(p["id"], mode, row["bytes"], row["samples"][0]["trace"]["dirs"], flush=True)
            trees.finish()
            result.update(tree=tree.TREE, maintenance=trees.maintenance())
            result["finished"] = True
    finally:
        g.bench.ENV.clear()
        g.bench.ENV.update(saved)
        (output/"report.json").write_text(json.dumps(result))


if __name__ == "__main__":
    run(study.arguments())
