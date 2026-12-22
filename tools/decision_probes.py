#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Black-box state witnesses. Only the generated disposable documents below are executed."""
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
from time import monotonic_ns as now, sleep

import decision_lab as lab


def controls():
    import review_corpus
    for project, pair in review_corpus.risks():
        yield project["id"], pair
    source = br"""\documentclass{article}
\usepackage{ifthen}
\begin{document}
\ifdefined\BranchProof Upper\else Lower\fi
\end{document}
"""
    a = {"control.tex": source}
    yield "package", [a, dict(a, **{"ifthen.sty": br"\ProvidesPackage{ifthen}\def\BranchProof{Here}"})]
    late = (br"""\documentclass{article}
\begin{document}
One.\newpage
\directlua{reading="North"}
""" + b"Still.\\newpage\n"*8 + br"""End \directlua{tex.sprint(reading)}.
\end{document}
""")
    yield "later", [{"control.tex": late.replace(b"North", mark)} for mark in (b"North", b"South")]
    valid = b"\\documentclass{article}\n\\begin{document}\nReady.\n\\end{document}\n"
    yield "repair", [{"control.tex": valid.replace(b"Ready.", mark)}
                     for mark in (b"Ready.", br"\UnknownHarbour")]


def stop(p):
    if p.poll() is None:
        os.killpg(p.pid, signal.SIGINT)
        try:
            p.wait(timeout=8)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
    return p.returncode


def cancel(work, arm, source):
    folder = work/"live"
    env = lab.environment(work, arm)
    main = "control.tex"
    cmd = (lab.external(arm, False, main) if arm != "stock" else
           [lab.STOCK, "--progname=lualatex", "--fmt=lualatex", *lab.g.base.TEX[1:-1], main])
    lab.g.stage(folder, source, False)
    first, _, _ = lab.invoke(cmd, folder, env, "control")
    pdf = folder/"control.pdf"
    before = lab.g.sha(pdf) if pdf.exists() else None
    trigger = br"""\directlua{local f=assert(io.open("inflight.nv","w")) f:write("B") f:close()}
\loop\iftrue\repeat"""
    (folder/main).write_bytes(source[main].replace(b"Ready.", trigger))
    with subprocess.Popen(cmd, env=env, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, start_new_session=True) as p:
        deadline = now()+40_000_000_000
        seen = False
        while p.poll() is None and now() < deadline:
            if any(work.rglob("inflight.nv")):
                seen = True
                break
            sleep(.05)
        status = stop(p)
    during = lab.g.sha(pdf) if pdf.exists() else None
    lab.g.stage(folder, source, False)
    final, _, _ = lab.invoke(cmd, folder, env, "control")
    after = lab.g.sha(pdf) if pdf.exists() else None
    if arm == "tenkana":
        lab.invoke([lab.TEN, "--clean", "lualatex", main], folder, env, "control")
    return dict(arm=arm, entered=seen, status=[first, status, final], pdf=[before, during, after],
                restored=(lab.fingerprint(pdf, {})[0] if after else None))


def watch(work, steps, refs, mode="dense"):
    """Observe whole-file replacements separately from the documented finished event."""
    env = lab.environment(work, "retex")
    if mode == "dense":
        env["RETEX_CHECKPOINT_MS"] = "1"
    elif mode == "off":
        env["RETEX_CHECKPOINTS"] = "0"
    folder = work/"live"
    pdf, rows = folder/"control.pdf", []
    lab.g.stage(folder, steps[0][1], False)
    cmd = [lab.RX, "--offline", "-no-shell-escape", "--message-format=json", "--watch", "control.tex"]
    raw = b""
    last, images = None, {}
    with subprocess.Popen(cmd, env=env, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, start_new_session=True) as p:
        try:
            for i, (label, files) in enumerate(steps):
                start = now()
                if i:
                    lab.g.stage(folder, files, False)
                row = dict(edit=label, seen=[])
                rows.append(row)
                while p.poll() is None and now()-start < 120_000_000_000:
                    if select.select([p.stdout], [], [], .005)[0]:
                        raw += os.read(p.stdout.fileno(), 65536)
                    if pdf.exists():
                        stat = pdf.stat()
                        sig = stat.st_mtime_ns, stat.st_size, stat.st_ino
                        if sig != last:
                            data = pdf.read_bytes()
                            if b"%%EOF" in data[-128:]:
                                sha = lab.digest(data)
                                row["seen"].append([now()-start, sha])
                                images[sha] = data
                                last = sig
                    while b"\n" in raw:
                        line, raw = raw.split(b"\n", 1)
                        with (work/"watch.log").open("ab") as log:
                            log.write(line+b"\n")
                        if line.startswith(b"{"):
                            event = json.loads(line)
                            if "finished" in event.values() or "finished" in event:
                                row.update(finished=now()-start, passes=event.get("passes"),
                                           status=event.get("status"))
                    if row.get("finished"):
                        break
                if not row.get("finished"):
                    break
                fields, _ = lab.fingerprint(pdf, {})
                row.update(pdf=fields["pdf"], diff=[k for k in fields if fields[k] != refs[i][0][k]
                                                    and k not in ("gid", "pdf")])
                with lab.bench.pdf_semantics.pymupdf.open(pdf) as doc:
                    row["last"] = doc[-1].get_text().strip()
        finally:
            rc = stop(p)
    # Read the captured versions only after the watch session has stopped.
    samples = {}
    for sha, data in images.items():
        (work/(sha+".pdf")).write_bytes(data)
        with lab.bench.pdf_semantics.pymupdf.open(stream=data, filetype="pdf") as doc:
            samples[sha] = [len(doc), doc[-1].get_text().strip()]
    return {"rows": rows, "exit": rc, "samples": samples}


def versions(out):
    """Test page-tree validity independently of extracted text or a transient change of hash."""
    import pypdf
    pair = dict(controls())["later"]
    steps = list(zip(("first", "edit", "undo"), [*pair, pair[0]]))
    refs = {i: (r["fields"], None) for i, r in enumerate(lab.load(out/"later.json")["clean"])}

    def leaves(node):
        obj = node.get_object()
        if obj is None:
            return ["missing-"+str(node.idnum)]
        if obj.get("/Type") == "/Pages":
            return [v for kid in obj["/Kids"] for v in leaves(kid)]
        return [str(obj.get("/Type"))]

    for mode in ("dense", "default", "off"):
        w = out/("preview-"+mode)
        w.mkdir()
        result = watch(w, steps, refs, mode)
        lab.write(w/"observed.json", result)
        result["tree"] = {}
        for sha in result["samples"]:
            pdf = w/(sha+".pdf")
            reader = pypdf.PdfReader(pdf)
            types = leaves(reader.root_object["/Pages"])
            if any(k != "/Page" for k in types):
                result["tree"][sha] = dict(size=pdf.stat().st_size, types=types)
                continue
            p = subprocess.run(["pdftotext", "-f", "10", "-l", "10", str(pdf), "-"],
                               capture_output=True, timeout=10)
            result["tree"][sha] = dict(size=pdf.stat().st_size, types=types, status=p.returncode,
                                       text=p.stdout.decode().strip(), warnings=p.stderr.count(b"\n"))
        lab.write(out/("preview-"+mode+".json"), result)


def mechanisms(out):
    files = dict(controls())["writes"][0]
    rows = []
    for arm, single, n in [("retex", False, 1), ("retex", True, 2), ("texres", True, 2)]:
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            w = Path(tmp)
            folder = w/"live"
            lab.g.stage(folder, files, False)
            env = lab.environment(w, arm)
            if not single:
                env["RETEX_NO_SNAPSHOT"] = "1"
            record = dict(arm=arm, single=single, nosnap=not single, calls=[])
            for _ in range(n):
                row = dict(proc=[])
                lab.ext_result(arm, folder, env, "control.tex", single, row)
                row.update(events=(folder/"audit.events").read_text(), pdf=lab.g.sha(folder/"control.pdf"))
                record["calls"].append(row)
            rows.append(record)
    lab.write(out/"mechanisms.json", rows)


def main(out, only):
    out.mkdir(exist_ok=True)
    for key, pair in controls():
        if only and key not in only:
            continue
        target = out/(key+".json")
        if target.exists():
            continue
        steps = list(zip(("first", "edit", "undo"), [*pair, pair[0]]))
        refs, cache, result = {}, {}, {}
        for arm in ["clean", "stock", "retex", "texres", "plain", "tenkana", "auto", "run"]:
            with tempfile.TemporaryDirectory(dir=out) as tmp:
                w = Path(tmp)
                if arm == "clean":
                    records = []
                    for i, step in enumerate(steps):
                        ref = {}
                        job = lab.one(w, arm, "control.tex", [step], ref, cache, witness=key)
                        if ref:
                            refs[i] = ref[0]
                        records.extend(job["rows"])
                else:
                    job = lab.one(w, arm, "control.tex", steps, refs, cache, witness=key)
                    records = job["rows"]
                result[arm] = records
                print(key, arm, [(r.get("error") or r.get("passes"), r.get("events"),
                                  r.get("text", [""])[-1][:12]) for r in records], flush=True)
        lab.write(target, result)
        if key == "later":
            w = out/"live-watch"
            w.mkdir()
            lab.write(out/"watch.json", watch(w, steps, refs))
        if key == "writes" and not (out/"mechanisms.json").exists():
            mechanisms(out)
        if key == "repair":
            rows = []
            for arm in ("stock", "retex", "texres", "tenkana"):
                with tempfile.TemporaryDirectory(dir=out) as tmp:
                    rows.append(cancel(Path(tmp), arm, pair[0]))
            lab.write(out/"cancel.json", rows)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--emit"]:
        dest = lab.OUT/"examples"
        dest.mkdir(parents=True)
        for key, pair in controls():
            for label, files in zip(("A", "B"), pair):
                path = dest/key/label
                path.mkdir(parents=True)
                for name, payload in files.items():
                    (path/name).write_bytes(payload)
        sys.exit()
    lab.bootstrap()
    lab.setup()
    lab.adopt()
    if sys.argv[1:] == ["--versions"]:
        versions(lab.OUT/"probes")
    else:
        main(lab.OUT/"probes", sys.argv[1:])
