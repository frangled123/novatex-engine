#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Three-way installed control and actual sparse reader counts."""
from pathlib import Path

if __package__:
    from . import build_bulk25 as build, verify_layout25 as chains, study25
else:
    import build_bulk25 as build
    import verify_layout25 as chains
    import study25

v, need, old = chains.v, chains.need, chains.native
BULK = dict(NOVATEX_BULK="1")
OPTIONS = {
    "stock": {}, "off": {}, "disabled": BULK,
    "NL": study25.flags("NL"), "withdraw": study25.flags("NL") | dict(NOVATEX_BULK="0"),
    "bulk": study25.flags("NL") | BULK, "invalid": study25.flags("NL") | dict(NOVATEX_BULK="other"),
}


def receipt(raw):
    layout = old.layout_record(raw)
    line, = [r for r in raw.splitlines() if r.startswith(b"NVBULK ")]
    tables, words = map(int, line.split()[1:])
    need(0 < tables < words and 0 < layout[1] < 243547 and words*4 <= layout[0], "Wrong bulk work")
    return [layout, [tables, words]]


def check(args):
    twins, root = args.twins.resolve(), args.checkpoint.resolve()
    info = build.verify(twins, root)
    need(info["audit"], "Use audited engine")
    out = build.native.destination(args.output)
    report = dict(binary=info["binary"], stock=info["erased"], layout=info["layout"],
                  link_ns=info["link_ns"], options=OPTIONS, rows=[])
    with v.lab.lab(args, out) as (work, setup, trees):
        live = work/"current"
        for key in ("core", "math", "lua"):
            files = {"main.tex": (v.FIXTURES/f"cases/{key}.tex").read_bytes()}
            ref, original = v.measure(setup, trees, live, "main.tex", files)
            v.lab.reset(live)
            for block in (0, 1):
                for mode in (reversed(OPTIONS) if block else OPTIONS):
                    launches = []

                    def execute(command, folder, env, stem, inputs):
                        sample, raw, end = v.study.execute(command, folder, env | OPTIONS[mode], stem)
                        why = [s.decode() for s in raw.splitlines() if s.startswith(b"NovaTeX ")]
                        expected = {"invalid": ["NovaTeX bulk fallback unsupported-mode"],
                                    "disabled": ["NovaTeX bulk fallback layout-disabled"]}
                        need(why == expected.get(mode, []), "Unexpected fallback "+str(why))
                        need((b"NVBULK " in raw) == (mode == "bulk") and
                             (b"NVLAYOUT " in raw) == ("NOVATEX_LAYOUT" in OPTIONS[mode]),
                             "Unexpected reader "+mode)
                        record = receipt(raw) if mode == "bulk" else (
                            [old.layout_record(raw), None] if b"NVLAYOUT " in raw else None)
                        if record and mode != "bulk":
                            need(record[0][1] == 243547, "Withdrawal changed reader")
                        launches.append([sample["ns"], sample["cpu_us"], sample["rss"], record, why])
                        return sample, raw, end

                    engine = setup["stock"] if mode == "stock" else root/"checkpoint"
                    _, row = v.measure(dict(setup, stock=engine, executor=execute), trees, live,
                                       "main.tex", files, ref=ref)
                    need(row["bytes"] == "identical" and row["evidence"] == original["evidence"] and
                         len(launches) == original["passes"], "Changed PDF, pass count or evidence")
                    report["rows"].append([key, block, mode, row["pdf_sha256"], row["evidence"], launches])
                    print(key, block, mode, launches[0][3], flush=True)
                    study25.save(out/"bulk.json", report)
                    v.lab.reset(live)
    need(build.verify(twins, root) == info, "Drift")
    report["complete"] = True
    study25.save(out/"bulk.json", report)


if __name__ == "__main__":
    p = v.lab.arguments()
    p.add_argument("--checkpoint", type=Path, required=True)
    p.add_argument("--chains", action="store_true")
    args = p.parse_args()
    if args.chains:
        chains.check(args, build, BULK)
    else:
        check(args)
