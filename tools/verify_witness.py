#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Fresh reference, identical auxiliary history, executable evidence and revocation tests."""
from functools import partial
import json
from pathlib import Path
import subprocess

if __package__:
    from . import arena_corpus as corpus, build_witness as build, witness
    from . import verify_delivery as delivery, verify_inflate as inflate
else:
    import arena_corpus as corpus
    import build_witness as build
    import witness
    import verify_delivery as delivery
    import verify_inflate as inflate

v, need = delivery.v, build.need
MODES = ("AB", "ABZ", "ABK", "ABKZ")


def counters(s):
    need(("spans" in s) == ("arena" in s) and "runs" not in s, "Detached token counters")
    if "events" in s:
        need(s["candidate"] and "execution" in s, "Missing execution")
    need((s["loader"] == "fresh") == ("inflate" in s) == ("buffers" in s),
         "Repeated format operation")
    if s["loader"] == "inherited":
        need(s["resume"] and s["boundary"], "Unowned format")


def check(work, setup, trees, directory, project, item, *, mode="ABZ", factory=witness.Reviewed):
    need(mode in MODES, "Bad mode")
    runner = partial(factory, inflate="Z" in mode)
    try:
        delivery.audit.compare(work, setup, trees, directory, project, item, "K" in mode, runner)
    except RuntimeError as exc:
        why = delivery.audit.diagnosis(exc, work/"current", Path(project[2]).stem)
        if why == "unclassified" or len(item["rows"]) != 1:
            raise
        delivery.audit.failed_reference(work, setup, trees, directory, project, item, "K" in mode, why, runner)
    for r in item["rows"]:
        if r["arm"] == "checkpoint":
            for s in r.get("samples", []):
                counters(s)
                need(("arena" in s) == s["kernel"] and
                     s["kernel"] == ("K" in mode and ("events" in s or s.get("reason") == "no-aux")),
                     "Wrong K arm")
                need((s["loader"] != "off") == ("Z" in mode and s["candidate"]), "Wrong Z arm")


class EngineOnly(witness.Reviewed):
    """Negative control only. Deliberately bypass the early text filter."""
    effects = staticmethod(lambda _: False)


class PrimitiveOnly(EngineOnly):
    """Also withhold the project label. Exercise deeper, independent guards."""
    def local_source(self, identity):
        return False


def effects(work, setup, trees, directory, report):
    live = work/"current"
    cases = {
        "clock": (br"\count255=\time", "clock-scan"),
        "alias": (br"\let\when\time\count255=\when", "clock-scan"),
        "indirect": (br"\count255=\csname time\endcsname", "clock-scan"),
        "active": (br"\catcode33=13 \def!{\time}\count255=!", "clock-scan"),
        "random": (br"\count255=\uniformdeviate100", "random-expansion"),
        "lua-table": (br'\directlua{assert(os.getenv("SOURCE_DATE_EPOCH"))}', None),
        "lua-env": (br'\directlua{assert(not os.getenv("NOVATEX_MISSING_ENV"))}', "lua-environment"),
        "lua-clock": (br'\directlua{local a = os.time()}', "lua-time"),
        "lua-random": (br'\directlua{local a = math.random()}', "lua-random"),
        "lua-write": (br'\directlua{local f=assert(io.open("main.events","ab"));'
                      br'f:write("Once");f:close()}', "lua-file"),
        # A second Lua handler can join an existing list without calling
        # callback.register. The project-input gate must catch that too.
        "lua-list": (br'\directlua{luatexbase.add_to_callback("pre_linebreak_filter",'
                     br'function(h) return h end,"observed")}', None),
        "lua-register": (br'\directlua{luatexbase.add_to_callback("process_output_buffer",'
                         br'function(h) return h end,"observed")}', "callback-change"),
    }
    for name, (action, expected) in cases.items():
        # A child input makes the action pass through expansion and the
        # actual primitive or Lua library, beyond the main input guard.
        files = {"main.tex": delivery.controls.OPEN + b"First.\\par\n\\input{extra}\nLast."+delivery.controls.END,
                 "extra.tex": action+b"\n"}
        need(witness.source_effects.unsafe(files["extra.tex"]), "Early guard lost "+name)
        outputs = []
        early = ("lua-input" if name.startswith("lua") else
                 "opaque-input" if name in ("active", "indirect") else "volatile-input")
        variants = [(None, None), (EngineOnly, early), (witness.Reviewed, None)]
        if expected:
            variants.append((PrimitiveOnly, expected))
        for executor, reason in variants:
            engine = directory/"checkpoint" if executor else setup["stock"]
            cfg = dict(setup, stock=engine)
            if executor:
                with executor(directory, setup["stock"]) as runner:
                    proof, row = v.measure(dict(cfg, executor=runner), trees, live, "main.tex", files, ref=ref)
                    need(row["evidence"] == outputs[0]["evidence"], "Effect drift "+name)
                    need(not runner.points, f"Retained effect {name} {executor.__name__} {row['samples']}")
                    for i, sample in enumerate(row["samples"]):
                        # Once the first pass created main.events the next
                        # preflight already sees an unknown output, even when
                        # the lexical guard is deliberately bypassed.
                        seen = i and name == "lua-write" and executor != witness.Reviewed
                        need(not sample["resume"] and sample["loader"] == "fresh" and
                             sample["reason"] == ("unknown-output" if seen else "dynamic") and
                             sample.get("retired") == (None if seen else reason),
                             f"Missing effect {name} {sample}")
            else:
                ref, row = v.measure(cfg, trees, live, "main.tex", files)
            if name == "lua-write":
                need((live/"main.events").read_bytes() == b"Once"*row["passes"], "Duplicate write")
            outputs.append(dict(evidence=row["evidence"], visual=row["visual"], passes=row["passes"],
                                writes=row["write_order"], decisions=[s.get("retired", s.get("reason"))
                                                                      for s in row["samples"]]))
            v.lab.reset(live)
        report[name] = outputs
        print("Blocked", name, expected, flush=True)


def controls(work, setup, trees, directory, args, report, factory):
    delivery.safeguards(work, setup, trees, directory, args, report.setdefault("controls", {}), executor=factory)
    if (work/"current").exists():
        v.lab.reset(work/"current")
    delivery.font_control(work, setup, trees, directory, args, report.setdefault("fonts", {}),
                          executor=factory, counters=counters)
    packed = (args.twins/"formats/lualatex.fmt").read_bytes()
    report["damage"] = inflate.damaged(work, trees.arms["B"], setup["stock"], directory/"checkpoint", packed)


def peak(work, setup, trees, directory):
    # ru_maxrss can inherit the Python harness's high-water mark across
    # exec. Fork again from a small, freshly executed shell, then measure
    # inside the loader at the instant both buffers and decoder coexist.
    rows = []
    for n, flag in enumerate((False, True, True, False)):
        live = work/"leaf"
        live.mkdir()
        (live/"main.tex").write_bytes(delivery.controls.OPEN+b"Measure."+delivery.controls.END)
        cmd = v.common.command(directory/"checkpoint" if flag else setup["stock"])
        env = trees.arms["B"] | {"NOVATEX_INFLATE": str(int(flag))}
        proc = subprocess.run(["/bin/sh", "-c", '"$@" & wait "$!"', "loader", *cmd],
                              cwd=live, env=env, capture_output=True, check=True, timeout=90)
        digest = delivery.g.sha(live/"main.pdf")
        need(not n or digest == rows[0][0], "Different loader result")
        row = [digest]
        if flag:
            fmt = inflate.decode(proc.stderr)
            line, = [s for s in proc.stderr.splitlines() if s.startswith(b"NVBUFFERS ")]
            src, dst, pre, high = map(int, line.split()[1:])
            need(src >= fmt[0] and dst >= fmt[1] and high > pre > 0, "Contaminated high-water mark")
            row += [fmt, [src, dst, pre, high]]
        rows.append(row)
        v.lab.reset(live)
    return rows


def run(args):
    directory = args.checkpoint.resolve()
    version = build.verify(args.twins.resolve(), directory)
    need(version["audit"], "Expected audit build")
    out = build.native.destination(args.output)
    report = dict(build=version, complete=False, results={}, mode=args.mode)
    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            if args.controls:
                controls(work, setup, trees, directory, args, report, witness.Reviewed)
            elif args.effects:
                effects(work, setup, trees, directory, report.setdefault("effects", {}))
            elif args.peak:
                report["peak"] = peak(work, setup, trees, directory)
            else:
                for key, group, entry, _, history in corpus.versions(args):
                    if args.only and key not in args.only:
                        continue
                    check(work, setup, trees, directory, (key, group, entry, history),
                          report["results"].setdefault(key, {}), mode=args.mode)
                    (out/"proof.json").write_text(json.dumps(report))
                need(not args.only or set(args.only) == report["results"].keys(), "Unknown project")
        need(build.verify(args.twins.resolve(), directory) == version, "Changed build")
        report["complete"] = True
    finally:
        (out/"proof.json").write_text(json.dumps(report))


if __name__ == "__main__":
    p = v.lab.arguments()
    for name in ("checkpoint", "tenkana", "ams", "manuals", "guides"):
        p.add_argument("--"+name, type=Path, required=True)
    p.add_argument("--mode", choices=MODES, default="ABZ")
    scope = p.add_mutually_exclusive_group()
    scope.add_argument("--only", action="append")
    scope.add_argument("--controls", action="store_true")
    scope.add_argument("--effects", action="store_true")
    scope.add_argument("--peak", action="store_true")
    run(p.parse_args())
