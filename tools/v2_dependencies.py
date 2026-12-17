# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise real executions and the #63 negative controls on the same indexed tree."""
import os
import shutil
import subprocess

if __package__:
    from . import verify_v2 as v
else:
    import verify_v2 as v

g, need = v.g, v.need


def existing(work, env, stock, package):
    """Use a private copy of the pinned TeX Live executable in this temporary lab only."""
    need(package and g.sha(package) == g.base.PACKAGE, "Expected #62 TeX Live Tenkana")
    directory = work/"bin"
    directory.mkdir()
    exe = directory/"tenkana"
    shutil.copyfile(package, exe)
    exe.chmod(0o700)
    (directory/"lualatex").symlink_to(stock)
    need(shutil.which("lualatex", path=env["PATH"]) == str(directory/"lualatex"), "Different TeX")
    return g.base.check_tool(exe, work, env)[0]


def ledger(folder, passes, previous=b""):
    data = (folder/"audit.events").read_bytes()
    need(data == previous + b"PB"*passes, "Missing, repeated or reordered append")
    return data


def negatives(work, env, cmd):
    results = {}
    for project, revisions in g.corpus.risks():
        key = project["id"]
        if key not in ("lua-read", "writes"):
            continue
        for arm, flags in (("plain", ["--no-snapshots"]), ("snap", [])):
            folder = work/(key+arm)
            data = results[key+"-"+arm] = []
            for files in revisions[:2 if key == "lua-read" else 1]:
                g.stage(folder, files, False)
                proc = subprocess.run([*cmd, "-v", *flags, *g.base.TEX[:-1], project["entry"]],
                                      cwd=folder, env=env, timeout=90, stdin=subprocess.DEVNULL,
                                      capture_output=True)
                info = g.base.trace((proc.stdout + proc.stderr).decode(errors="replace"))
                need(not proc.returncode, "Counterexample command failed")
                if key == "writes":
                    text = (folder/"audit.events").read_text()
                    need(info["passes"] == 2 and text == ("PBPB" if arm == "plain" else "PBB"),
                         "Recheck snapshot side effect")
                else:
                    with g.bench.pdf_semantics.pymupdf.open(folder/"control.pdf") as pdf:
                        text = pdf[0].get_text().split()[0]
                    need(text == "North" and (not data or info["passes"] == 0),
                         "Recheck missing input dependency")
                data.append([info["passes"], text])
            print("Earlier implementation", key, arm, data, flush=True)
    return results


DYNAMIC = br"""\documentclass{article}
\newcount\depthcount \depthcount=17
\directlua{local f=assert(io.open("stage.txt","r"))
  mark=assert(f:read("l")) assert(f:close())
  assert(type(os.time())=="number")
  math.randomseed(81)
  mark=mark .. os.getenv("DECK") .. tostring(math.random(100))
  luatexbase.add_to_callback("pre_linebreak_filter",function(head)
    texio.write_nl("log","V2-current-"..mark)
    return head
  end,"observe current")}
\def\showline#1/#2;{#2/#1}
\def\reading{\showline Bright/Day;}
\begin{document}\reading\ \the\depthcount\ \directlua{tex.sprint(mark)}.
\end{document}
"""


def compare_clean(first, current):
    """Cumulative appends are checked against retained stock separately."""
    before, after = first[0], current[0]
    need(not g.bench.differences(before, after) and
         all(before[k] == after[k] for k in ("glyphs", "aux", "warnings")) and
         g.base.layout.byte_difference(first[1], current[1]) != "other", "Different clean output")


def damage(work, engine, env, previous):
    """Never hand an unverified or partially sealed generation to another pass."""
    folder = work/"damaged"
    folder.mkdir()
    (folder/"main.tex").write_bytes(v.NESTED)
    size = os.fstat(previous).st_size
    for issue in ("short", "flip", "unsealed"):
        with v.v2_state.Session("D") as other:
            cfg, (out,) = other.begin(env)
            fake = os.memfd_create("nv2-test", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
            try:
                length = size-int(issue == "short")
                need(os.sendfile(fake, previous, 0, length) == length, "Short history copy")
                if issue == "flip":
                    os.pwrite(fake, bytes([os.pread(fake, 1, size-9)[0] ^ 1]), size-9)
                if issue != "unsealed":
                    v.v2_state.seal(fake)
                cfg["NOVATEX_V2_READ"] = str(fake)
                proc = subprocess.run(v.common.command(engine), env=cfg, cwd=folder, pass_fds=(fake, out),
                                      capture_output=True, timeout=25, stdin=subprocess.DEVNULL)
                need(proc.returncode == 1 and b"rejected D " in proc.stderr and
                     not (folder/"main.pdf").exists(), "Accepted "+issue+" history")
            finally:
                os.close(fake)
    print("Rejected damaged, unsealed and truncated history", flush=True)


def verify_history(work, setup, trees, engine, key, files, modes):
    live = work/"current"
    refs, same, results = [], [], []
    env = trees.arms["B"]
    if key == "shadow":
        lower = work/"lower"
        lower.mkdir()
        (lower/"gauge.tex").write_bytes(br"\def\marking{Lower}")
        env["TEXINPUTS"] = f".:{lower}:"
    try:
        for arm in ("clean", "retained", modes):
            previous = b""
            trace = []
            with v.v2_state.Session(modes) as session:
                for i, sources in enumerate(files):
                    env["DECK"] = ("Early", "Later")[i]
                    g.stage(live, sources, key == "timestamp")
                    if arm == modes:
                        proof, row = v.measure(dict(setup, session=session), trees, live, "control.tex",
                                               sources, exe=engine, modules=modes, ref=same[i][0])
                        need(row["evidence"] == same[i][1], "Effect or selection changed in "+key)
                        for sample in row["samples"]:
                            d = sample["trace"]["D"]
                            trace.append(d)
                            need(d[0] == len(trace) and (d[8] > 0) == (len(trace) > 1), "No history reuse")
                    else:
                        proof, row = v.measure(setup, trees, live, "control.tex", sources)
                        if arm == "clean":
                            refs.append(proof)
                        else:
                            compare_clean(refs[i], proof)
                            same.append((proof, row["evidence"]))
                    if key == "writes":
                        previous = ledger(live, row["passes"], b"" if arm == "clean" else previous)
                        need(row["write_closes"]["audit.events"] == 2*row["passes"], "Unclosed writes")
                    if key == "dynamic":
                        log = (live/"control.log").read_text()
                        need("V2-current-"+("ShoreEarly", "FieldLater")[i] in log, "Stale callback")
                    if arm == "clean":
                        v.lab.reset(live)
                    elif arm == modes:
                        results.append(dict(key=key, modules=modes, ledger=previous.decode(),
                                            state=session.resident_bytes(), **v.summary(row)))
                if arm == "D":
                    damage(work, engine, env, session.previous)
            if live.exists():
                v.lab.reset(live)
        need(refs[0][0]["pages"] != refs[1][0]["pages"], "Invisible edit "+key)
        need(sum(d[5]+d[6] for d in trace) > 0, "Missing invalidations")
        print(key, modes, [r["pages"] for r in results], [d[5:9] for d in trace],
              previous.decode(), flush=True)
        return results
    finally:
        env.pop("DECK", None)
        env.pop("TEXINPUTS", None)


def controls(package):
    def run(work, setup, trees, engine):
        env = trees.arms["B"]
        tool = existing(work, env, setup["stock"], package)
        cases = negatives(work, env, tool)
        samples = []
        for p, revisions in g.corpus.risks():
            samples.extend(verify_history(work, setup, trees, engine, p["id"], revisions, "ABCD"))
        files = [{"control.tex": DYNAMIC, "stage.txt": b"Shore\n"},
                 {"control.tex": DYNAMIC.replace(b"Bright", b"Yellow").replace(b"=17", b"=19"),
                  "stage.txt": b"Field\n"}]
        for modules in ("D", "ABCD"):
            samples.extend(verify_history(work, setup, trees, engine, "dynamic", files, modules))
        return dict(negative=cases, samples=samples)
    return run
