#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Local Linux experiment, with only the pinned inputs. No downloads or installs."""
import base64
import ctypes
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from time import monotonic_ns as now, sleep

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "benchmarks/general/round32"
OUT = ROOT / "out/round32"
V3 = OUT / "input31"
SHA = "ab2b7c9d25c654c2d2ad1e63b71dad4096664975"
PANEL = "tide logbook node-callback parabola pgfplotsexample etb-exam etb-report news25 bibliography".split()
ARMS = "stock retex texres auto tenkana bulk withdraw store run".split()
BULK = ROOT / "out/round25/timed"
RUN = ROOT / "out/round31/timed"
TEN = ROOT / "out/round12/vetted/tenkana"
RX, TR = OUT / "get/retex", OUT / "get/texres"
PINS = {
    RX: "9d4d7daeaf5568ec864f796366ef6a06083f902446db0ba321894f1f457ebdd1",
    TR: "d2b937c96f20cb6275068ae117e3e9233dcf3dfc66191a79b7f3fd66c6681540",
    TEN: "7c929457bd0a58243991ccb85f657e29bc14551eaeb1fa9a0df86835fad625d7",
    BULK/"checkpoint": "53b3f1cb780b6f9628946c4ea2d18085e1acacd9ff281060e91b9a69220d2760",
    RUN/"checkpoint": "52387ef6e19999169dc76b1305380dd1a35617e2cc54c167d216b436f9fa503c",
}


def check(test, message):
    if not test:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(data):
    return json.dumps(data, separators=(",", ":"), ensure_ascii=True).encode()


def load(path):
    return json.loads(path.read_bytes())


def write(path, data):
    with path.open("xb") as f:
        f.write(encode(data)+b"\n")


def offline():
    # Allow local Unix IPC for forked processes. No Internet sockets, even for package lookup.
    s = ctypes.CDLL("libseccomp.so.2")
    s.seccomp_init.restype = ctypes.c_void_p
    ctx = ctypes.c_void_p(s.seccomp_init(0x7fff0000))
    rule = (ctypes.c_uint64 * 3)(1 << 32, 1, 0)  # argument 0, SCMP_CMP_NE, AF_UNIX
    call = s.seccomp_syscall_resolve_name(b"socket")
    check(ctx and call >= 0 and not s.seccomp_rule_add_array(ctx, 0x50001, call, 1, rule)
          and not s.seccomp_load(ctx), "Socket filter unavailable")
    s.seccomp_release(ctx)


def extra(args):
    for key, src in load(DATA/"sources.json").items():
        etb = key.startswith("etb-")
        b = ((OUT/"get"/(key[4:]+".tex")).read_bytes() if etb
             else gzip.decompress((args.guides/src["path"]).read_bytes()))
        check(digest(b) == src["sha256"], "Different public source")
        i = src["offset"]
        a = {"main.tex": b}
        yield key, "etb" if etb else "distribution", "main.tex", [
            ("first", a), ("edit", {"main.tex": b[:i]+b"!"+b[i:]}), ("undo", a)], None, None
    a = {k: (ROOT/"benchmarks/workloads"/k).read_bytes() for k in ("bibliography.tex", "sources.bib")}
    b = {k: v.replace(b"spring", b"autumn") for k, v in a.items()}
    c = {k: v.replace(b"2025", b"2026") for k, v in b.items()}
    yield "bibliography", "control32", "bibliography.tex", [
        ("first", a), ("body", b), ("external", c)], None, None
    rtl = br"""\documentclass{article}
\begin{document}
\hbox dir TRT to 120pt{ABC\hfil 123}\par
\hbox dir TRT to 160pt{ABC}
\end{document}
"""
    yield "rtl", "control32", "main.tex", [
        ("first", {"main.tex": rtl}), ("edit", {"main.tex": rtl.replace(b"ABC", b"XYZ")})], None, None


def prepare():
    p = h.v.lab.arguments()
    for name in ("guides", "pictures", "ams", "manuals"):
        p.add_argument("--"+name, type=Path, required=True)
    args = p.parse_args(sys.argv[2:])
    check(args.output.resolve() == OUT, "Keep results in the private lab")
    lab = OUT/"lab"
    lab.mkdir()
    env, setup = h.v.study.runtime(args, lab)
    trees = h.v.lab.Indexed(env, lab)
    env = trees.arms["B"]
    check(g.sha(BULK/"ledger.so") == "f11dfb3b840af559bb4bcefce953d033e24f262218f53fbdba0d3fea135a62a2", "ledger")
    (lab/"bin").mkdir()
    (lab/"bin/lualatex").symlink_to(setup["stock"])
    check(setup["format"] == "0d1844a12fce624215be08201ddf1d5984113282999a8aeda39cd07a4208c520",
          "Different format")
    write(lab/"env.json", [env, str(setup["stock"])])
    baseline = load(V3/"benchmarks/general/round31/history.json")
    items = {}
    for key, kind, entry, history, why, _ in [*h.inputs(args), *h.selected(), *extra(args)]:
        if why:
            history = history[:1]
        rows = []
        for i, (label, files) in enumerate(history):
            rev = g.corpus.revision(files)
            if key in baseline:
                old = baseline[key]
                check(old["failed"] == why and old["rows"][i][int(bool(why)):][:2] == [label, rev],
                      "History changed: "+key)
            rows.append([label, rev, {k: base64.b64encode(v).decode() for k, v in files.items()}])
        items[key] = [kind, entry, why, rows]
    check(list(items)[:117] == list(baseline) and len(items) == 128, "Different population")
    trees.finish()
    write(lab/"inputs.json", items)
    print(len(items), "histories", len(trees.catalog), "resources", trees.indexes)


def history(key):
    kind, entry, why, rows = ITEMS[key]
    return entry, [(label, {k: base64.b64decode(b) for k, b in files.items()})
                   for label, _, files in rows]


def bootstrap():
    global h, g, bench
    check(sys.platform == "linux" and os.getuid() and ROOT == Path.cwd(), "Private Linux checkout only")
    check(subprocess.check_output(["git", "-C", V3, "rev-parse", "HEAD"]).decode().strip() == SHA,
          "Different V3 worktree")
    subprocess.run(["git", "-C", V3, "diff", "--quiet", SHA], check=True)
    sys.path.insert(0, str(V3/"tools"))
    import vthree_history as h
    g, bench = h.v.g, h.v.g.bench
    for path, pin in PINS.items():
        check(g.sha(path) == pin, "Different engine "+path.name)
    offline()


def adopt():
    # Tenkana intentionally detaches its per-project helpers. This isolated
    # worker must own them even on containers whose init does not reap.
    check(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "Cannot adopt holders")


def drained():
    until = now()+5_000_000_000
    while now() < until:
        try:
            if not os.waitpid(-1, os.WNOHANG)[0]:
                sleep(.02)
        except ChildProcessError:
            return
    raise RuntimeError("Live holder after cleanup")


def environment(work, arm, cold=False):
    for n in ("home", "tmp", "xdg"):
        (work/n).mkdir()
    cache = work/"fonts" if cold else WARM
    cache.mkdir(exist_ok=True)
    xd = work/"xdg" if arm in ("retex", "texres", "tenkana", "plain") else cache
    if arm == "retex" and not cold:
        shutil.copytree(OUT/"smoke/cache/retex", xd/"retex")
    return dict(ENV, HOME=str(work/"home"), TMPDIR=str(work/"tmp"), XDG_CACHE_HOME=str(xd),
                TEXMFCACHE=str(cache), TEXMFVAR=str(cache), RETEX_OFFLINE="1",
                TEXMF=ENV["TEXMF"].replace(ENV["TEXMFVAR"], str(cache)),
                NO_COLOR="1", TENKANA_TTL="300", TENKANA_SAVE_LIMIT="0")


def invoke(cmd, folder, env, stem):
    """Observe exit, wait4 high-water mark and first close/rename of a PDF."""
    import select
    import struct
    lib = ctypes.CDLL(None)
    fd = lib.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    check(fd >= 0, "inotify")
    first = None
    try:
        check(lib.inotify_add_watch(fd, os.fsencode(folder), 8 | 128) >= 0, "watch")
        with tempfile.TemporaryFile(dir=env["TMPDIR"]) as log:
            start = now()
            with subprocess.Popen(cmd, env=env, cwd=folder, stdin=subprocess.DEVNULL, stdout=log,
                                  stderr=subprocess.STDOUT, start_new_session=True) as proc:
                pidfd = os.pidfd_open(proc.pid)
                try:
                    while True:
                        remaining = 120-(now()-start)/1e9
                        if remaining <= 0:
                            os.killpg(proc.pid, signal.SIGKILL)
                            proc.wait()
                            raise TimeoutError("timeout")
                        ready = select.select([pidfd, fd], [], [], remaining)[0]
                        if fd in ready:
                            buf = os.read(fd, 65536)
                            pos = 0
                            while pos < len(buf):
                                size = struct.unpack_from("I", buf, pos+12)[0]
                                pos += 16
                                if buf[pos:pos+size].rstrip(b"\0") == os.fsencode(stem+".pdf"):
                                    first = first or now()-start
                                pos += size
                        if pidfd in ready:
                            break
                    _, status, usage = os.wait4(proc.pid, 0)
                    proc.returncode = os.waitstatus_to_exitcode(status)
                finally:
                    os.close(pidfd)
            elapsed = now()-start
            log.seek(0)
            return proc.returncode, log.read(), [elapsed, usage.ru_maxrss, first]
    finally:
        os.close(fd)


def fingerprint(pdf, cache):
    data = pdf.read_bytes()
    key = digest(data)
    if key not in cache:
        f = bench.fingerprint(pdf, 72)
        pages = f["pages"]
        result = {"pages": len(pages), "pdf": key}
        for field in bench.pdf_semantics.PAGE_FIELDS:
            result[field] = digest(encode([p[field] for p in pages]))
        for field in bench.pdf_semantics.DOCUMENT_FIELDS:
            result[field] = digest(encode(f[field]))
        with bench.pdf_semantics.pymupdf.open(stream=data, filetype="pdf") as doc:
            result["images"] = digest(encode([[(tuple(i["bbox"]), i["width"], i["height"],
                                                i["digest"].hex()) for i in p.get_image_info(hashes=True)]
                                               for p in doc]))
            result["gid"] = digest(encode([[v[1] for s in p.get_texttrace() for v in s["chars"]]
                                           for p in doc]))
        cache[key] = result
    return cache[key], data


def fileset(folder, excluded):
    return {p.name: g.sha(p) for p in sorted(folder.iterdir()) if p.is_file()
            and p.name not in excluded and not p.name.endswith((".pdf", ".log", ".fls", ".synctex.gz",
                                                                ".blg", ".synctex", ".synctex(busy)"))}


def proof(folder, stem, aux, log, files, cache, single, row):
    check(all((folder/k).read_bytes() == b for k, b in files.items()), "input-changed")
    pdf = folder/(stem+".pdf")
    check(pdf.exists(), "no-pdf")
    fields, data = fingerprint(pdf, cache)
    generated = fileset(folder, files)
    if aux != folder:
        generated.update(fileset(aux, files))
    warnings = [line.strip() for line in log.splitlines() if re.search(
        r"Warning:|Underfull |Overfull |Missing character:|^!|^NV32-", line)]
    fields = dict(fields, files=digest(encode(sorted(generated.items()))),
                  warnings=digest(encode(warnings)))
    if (folder/"audit.events").exists():
        row["events"] = (folder/"audit.events").read_text()
    if stem == "control":
        with bench.pdf_semantics.pymupdf.open(pdf) as doc:
            row["text"] = [p.get_text().strip()[:36] for p in doc]
    if not single and (bench.REPEAT.search(log) or bench.BAD.search(log)):
        row["error"] = "unsettled" if bench.REPEAT.search(log) else "bad-log"
    return fields, data


def external(arm, single, entry):
    if arm == "retex":
        return [RX, "--offline", "--verbose", "-no-shell-escape",
                *(["--compat=lualatex", "--passes=1", "-interaction=nonstopmode",
                   "-halt-on-error", "-file-line-error"] if single else []), entry]
    if arm == "texres":
        return [TR, *(["lualatex", "-interaction=nonstopmode", "-halt-on-error", "-file-line-error"]
                      if single else ["-lualatex"]), "-no-shell-escape", entry]
    return [TEN, "-v", *(["--single"] if single else []),
            *(["--no-snapshots"] if single or arm == "plain" else []), *g.base.TEX[:-1], entry]


def ext_result(arm, folder, env, entry, single, row):
    stem = Path(entry).stem
    if arm == "retex" and single:
        env = dict(env, RETEX_NO_SNAPSHOT="1")
    rc, raw, rec = invoke(external(arm, single, entry), folder, env, stem)
    row["proc"].append(rec)
    row["rc"] = rc
    text = raw.decode(errors="replace")
    aux = folder
    if not single:
        if arm == "retex":
            dirs = list((folder/".retex").glob("*/"+stem+".log"))
            if dirs:
                aux = dirs[0].parent
            if "as pdflatex" in text:
                row["route"] = "pdflatex"
            n = re.findall(r"(\d+) pass(?:es)?\b", text)
            row["passes"] = int(n[-1]) if n else None
        elif arm == "texres":
            dirs = list(Path(env["XDG_CACHE_HOME"]).glob("tex-rs/texmk/jobs/*/aux/"+stem+".log"))
            if dirs:
                aux = dirs[0].parent
            n = re.findall(r"(\d+) TeXres pass", text)
            row["passes"] = int(n[-1]) if n else (0 if re.search(r"up.to.date|cached", text, re.I) else None)
        elif not rc:
            trace = g.base.trace(text)
            row.update(passes=trace["passes"], modes=trace["events"], reason=trace["reason"])
    else:
        row["passes"] = 1 if not rc else None
    if "bibtex" in text.lower() or "biber" in text.lower():
        row["bibMention"] = True
    if rc or row["passes"] is None:
        row["error"] = "exit" if rc else "unknown-passes"
        row["raw"] = text[-1800:]
    return aux


def native(arm, folder, env, entry, files, single, row, runner):
    stem = Path(entry).stem
    exe = STOCK if arm in ("clean", "stock") else (BULK if arm in ("auto", "bulk") else RUN)/"checkpoint"
    cmd = [exe, "--progname=lualatex", "--fmt=lualatex", *g.base.TEX[1:-1], entry]
    cfg = env
    if arm not in ("auto", "clean", "stock"):
        cfg = dict(env, **h.control.study.bench.BULK)
        if arm != "bulk":
            cfg["NOVATEX_V3"] = {"withdraw": "0"}.get(arm, arm)
    before = g.auxiliary(folder)
    for n in range(1, 6):
        row["passes"] = n
        for ext in (".pdf", ".log"):
            (folder/(stem+ext)).unlink(missing_ok=True)
        if runner is None:
            rc, raw, rec = invoke(cmd, folder, cfg, stem)
            row["proc"].append(rec)
            if rc or b"NovaTeX " in raw:
                row.update(error="exit" if rc else "fallback", rc=rc, raw=raw[-1800:].decode(errors="replace"))
                break
        else:
            s, raw, _ = runner(cmd, folder, cfg, stem, files)
            check(bool(s["resume"]) == bool(s.get("boundary")), "Unbound restore")
            row["proc"].append([s["ns"], s["rss"], None])
            mode = ("init" if (s.get("boundary") or {}).get("initial") else "body") if s["resume"] else "full"
            row.setdefault("modes", []).append(mode if s["candidate"] else "fallback")
            row.setdefault("guard", []).append([s["guard"], s.get("reason") or s.get("retired") or "",
                                                len(s.get("saved", [])), s.get("invalidated", 0)])
        if single:
            break
        if n == 1 and (b"\\bibliography{" in files[entry] or b"\\bibdata{" in
                       ((folder/(stem+".aux")).read_bytes() if (folder/(stem+".aux")).exists() else b"")):
            rc, _, rec = invoke(["bibtex", stem], folder, env, stem)
            row.update(bib=rec)
            if rc:
                row.update(error="bibtex", rc=rc)
                break
        after = g.auxiliary(folder)
        log = (folder/(stem+".log")).read_text(errors="replace")
        if before == after and not bench.REPEAT.search(log):
            break
        before = after
    else:
        row["error"] = "nonconvergent"
    return folder


def diagnostics(exc, folder, stem, row):
    row.setdefault("error", type(exc).__name__)
    if isinstance(exc, h.ParseError):
        row["error"] = "invalid-pdf-bbox-xml"
        row["line"] = list(exc.position)
    if (folder/(stem+".log")).exists():
        try:
            why = h.check.diagnosis(exc, folder, stem)
            if why != "unclassified":
                row["diagnosis"] = why
            elif row["error"] != "invalid-pdf-bbox-xml":
                row["diagnosis"] = h.rejection(exc, folder, stem+".tex")
        except (ValueError, RuntimeError):
            pass


def one(work, arm, entry, steps, refs, cache, *, single=False, cold=False, witness="", keep=False):
    folder = work/"live"
    folder.mkdir()
    env = environment(work, arm, cold)
    if witness == "shadow":
        (work/"gauge.tex").write_bytes(br"\def\marking{Lower}")
        env["TEXINPUTS"] = ".:"+str(work)+":"
    stem = Path(entry).stem
    rows = []
    runner = None
    setup = now()
    if arm == "auto":
        runner = h.control.study.bench.audit.ENGINE(BULK, STOCK, adapt=True, timeout=120)
        runner.__enter__()
    result = {"arm": arm, "open": now()-setup, "rows": rows}
    last = {}
    try:
        for i, (label, files) in enumerate(steps):
            for name in last.keys()-files.keys():
                (folder/name).unlink()
            g.stage(folder, files, witness == "timestamp")
            last = files
            row = {"proc": [], "revision": g.corpus.revision(files), "edit": label}
            rows.append(row)
            start = now()
            try:
                if arm in ("retex", "texres", "tenkana", "plain"):
                    aux = ext_result(arm, folder, env, entry, single, row)
                else:
                    aux = native(arm, folder, env, entry, files, single, row, runner)
                logpath = aux/(stem+".log")
                log = logpath.read_text(errors="replace") if logpath.exists() else ""
                if row.get("error") or not log:
                    row["location"] = re.findall(r"(?:control|fault)\.tex:(\d+)|^l\.(\d+)",
                                                 row.get("raw", "")+"\n"+log, re.M)[:3]
                    raise RuntimeError(row.get("error", "missing-log"))
                pdf = folder/(stem+".pdf")
                check(pdf.is_file(), "no-pdf")
                shutil.copyfile(pdf, work/"release.tmp")
                os.replace(work/"release.tmp", work/"release.pdf")
                row["ns"] = now()-start
                if arm in ("tenkana", "plain"):
                    points = g.base.observe(None, folder, STOCK)
                    if points:
                        row["resident"] = points
                if runner:
                    row["pss"] = runner.resident()["Pss"]
                fields, data = proof(folder, stem, aux, log, files, cache, single, row)
                row["fields"] = fields
                if witness and stem == "control":
                    with bench.pdf_semantics.pymupdf.open(pdf) as doc:
                        row["resources"] = bench.pdf_semantics.font_resources(
                            doc[0], set(bench.pdf_semantics.font_name(f[3]) for f in doc[0].get_fonts()))
                if arm == "clean" or (single and arm == "stock" and i not in refs):
                    refs[i] = (fields, data)
                if not row["passes"] and i and steps[i-1][1] != files:
                    row["hitAfterChange"] = True
                if i in refs:
                    ref, orig = refs[i]
                    row["bytes"] = g.base.layout.byte_difference(orig, data)
                    row["diff"] = [k for k in fields if fields[k] != ref[k] and k not in ("pdf", "gid")]
                if "error" in row and arm in ("clean", "stock"):
                    diagnostics(ValueError("rejected"), folder, stem, row)
            except Exception as exc:
                row.setdefault("ns", now()-start)
                diagnostics(exc, folder, stem, row)
                row["local"] = str(exc)[-600:]
            row["audit"] = now()-start-row["ns"]
            if row.get("error") and not witness:
                break
    finally:
        close = now()
        if runner:
            runner.__exit__(None, None, None)
        if arm in ("tenkana", "plain"):
            rc, _, _ = invoke([TEN, "--clean", "lualatex", entry], folder, env, stem)
            check(not rc, "Tenkana cleanup")
            drained()
        result["close"] = now()-close
        if not keep:
            for path in (folder, work/"home", work/"tmp", work/"xdg", work/"fonts"):
                if path.exists():
                    shutil.rmtree(path)
    return result


def screen(key, work, out):
    entry, steps = history(key)
    refs, cache, runs = {}, {}, []
    for arm in "clean stock retex texres auto tenkana run withdraw store bulk".split():
        for i, part in enumerate(([s] for s in steps) if arm == "clean" else [steps]):
            local = {} if arm == "clean" else refs
            r = one(work, arm, entry, part, local, cache)
            if arm == "clean":
                if 0 in local:
                    refs[i] = local[0]
                if i:
                    runs[0]["rows"].extend(r["rows"])
                else:
                    runs.append(r)
            else:
                runs.append(r)
            if arm in ("clean", "stock") and (ITEMS[key][2] or any(
                    x.get("error") or x.get("diff") for x in r["rows"])):
                return runs
        write(out/(key+"."+arm), runs[-1])
    return runs


def setup():
    global ITEMS, ENV, STOCK, WARM
    ENV, stock = load(OUT/"lab/env.json")
    STOCK = Path(stock)
    check(g.sha(STOCK) == "a42d5f5f1aa57b538abbc7b9c24c64792fe7aae2c1f0a0eb16fbd2f2498f2a28", "stock")
    raw = (OUT/"lab/inputs.json").read_bytes()
    check(digest(raw) == "619130cd8f7e77f98b1849f882208d035b22febe3ffa4578bb7d8ec87154c058",
          "Different input set")
    ITEMS = json.loads(raw)
    WARM = OUT/"lab/cache"
    for tag, pin in [("0711.2834v1", "d64a50bfe84861fbd13b0d38075a2d1c1f73c8241a3457504b376b1156640e8a"),
                     ("0801.1731v1", "e0be6f5c6f4cf5ada85ebb49eff9b7dec26e791c175ecefbf06db360feb28185")]:
        path = OUT/"get"/tag
        if path.exists():
            raw = path.read_bytes()
            check(digest(raw) == pin, "Wrong arXiv file")
            source = gzip.decompress(raw)
            rev = g.corpus.revision({"main.tex": source})
            ITEMS[tag] = ["arxiv", "main.tex", None,
                          [["first", rev, {"main.tex": base64.b64encode(source).decode()}]]]


def complete(work, key, series):
    entry, all_steps = history(key)
    single, cold = series == "single", series == "empty"
    steps = all_steps[:1] if single or cold else all_steps
    result = {"key": key, "series": series, "runs": [], "baseline": []}
    refs = {}
    for i, step in enumerate(steps):
        ref = {}
        session = one(work, "clean", entry, [step], ref, {}, single=single, cold=cold)
        result["baseline"].append(session["rows"][0])
        if session["rows"][0].get("error"):
            return result
        refs[i] = ref[0]
    arms = [a for a in ARMS if not (single and a == "auto")]
    offset = PANEL.index(key) % len(arms)
    order = arms[offset:]+arms[:offset]
    for turn, sequence in enumerate((order, order[::-1])):
        for arm in sequence:
            run = one(work, arm, entry, steps, refs, {}, single=single, cold=cold)
            if series == "full":
                run["export"] = one(work, arm, entry, steps[-1:], {0: refs[len(steps)-1]}, {})
            result["runs"].append(run)
            print(key, series, turn, arm, len(run["rows"]), run["rows"][-1].get("error"), flush=True)
            write(work.parent/(series+"-"+key+"-"+str(turn)+"-"+arm+".partial"), run)
    return result


def timed(out):
    adopt()
    for series in ("full", "single", "empty"):
        for key in (PANEL if series != "empty" else ("tide", "parabola")):
            path = out/(series+"-"+key+".json")
            if path.exists():
                continue
            with tempfile.TemporaryDirectory(dir=out) as tmp:
                loadavg = os.getloadavg()
                r = complete(Path(tmp), key, series)
                r["load"] = [loadavg, os.getloadavg()]
                write(path, r)


def shard(keys, out):
    global WARM
    adopt()
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        # The AB monitor owns this entire namespace. Even a transient font
        # writability check in a different process would invalidate a restore.
        WARM = shutil.copytree(STOCK.parent.parent/"cache", work/"warm")
        for key in keys:
            if (out/(key+".json")).exists():
                continue
            print("start", key, flush=True)
            result = screen(key, work, out)
            write(out/(key+".json"), result)
            print(key, [(r["arm"], len(r["rows"]), r["rows"][-1].get("error"),
                         r["rows"][-1].get("diff")) for r in result], flush=True)


if __name__ == "__main__":
    bootstrap()
    if sys.argv[1] == "prepare":
        prepare()
        sys.exit()
    setup()
    check(sys.argv[1] in ("timed", "screen3"), "Choose prepare, screen3 or timed")
    out = OUT/sys.argv[1]
    out.mkdir(exist_ok=True)
    if sys.argv[1] == "timed":
        check(all((OUT/"screen3"/(k+".json")).exists() for k in ITEMS), "Screen first")
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            WARM = shutil.copytree(STOCK.parent.parent/"cache", Path(tmp)/"warm")
            timed(out)
    else:
        keys = list(ITEMS)
        n = int(sys.argv[2])
        check(1 <= n <= 4, "One to four correctness shards")
        children = []
        for i in range(n):
            pid = os.fork()
            if not pid:
                shard(keys[i::n], out)
                sys.exit(0)
            children.append(pid)
        check(not any([os.waitpid(pid, 0)[1] for pid in children]), "Incomplete shard")
