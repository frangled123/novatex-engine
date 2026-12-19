#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the real installed decoder and same-name replacement in a private tree."""
import gzip
import json
import os
from pathlib import Path
import tempfile

if __package__:
    from . import build_native24 as build
else:
    import build_native24 as build

v, need = build.boot.v, build.need


def layout_record(raw):
    line, = [s for s in raw.splitlines() if s.startswith(b"NVLAYOUT ")]
    size, calls, verify, install = map(int, line.split()[1:])
    need(size == 15385854 and 0 < calls < 1235926 and min(verify, install) > 0, "Incomplete native load")
    return [size, calls, verify, install]


def replacements(work, env, engine, packed, ref):
    raw = gzip.decompress(packed)
    crc = packed[:-8]+bytes([packed[-8] ^ 1])+packed[-7:]
    stamp = packed[:4]+bytes([packed[4] ^ 1])+packed[5:]
    cases = [("stamp", stamp, True), ("bad-crc", crc, False), ("truncated", gzip.compress(raw[:-4]), False),
             ("suffix", gzip.compress(raw+bytes(4)), False), ("transparent", raw, True),
             ("invalid-mode", packed, True), ("restored", packed, True)]
    source = br"\documentclass{article}\begin{document}Loader.\end{document}"
    results = {}
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        path = Path(tmp)/"lualatex.fmt"
        for name, payload, ok in [("stock", packed, True), *cases]:
            fresh = path.with_suffix(".new")
            fresh.write_bytes(payload)
            os.utime(fresh, (1234567890, 1234567890))
            fresh.replace(path)
            live = work/"current"
            live.mkdir()
            flags = dict(env, TEXFORMATS=tmp, NOVATEX_INFLATE="1")
            p = v.common.invoke(ref if name == "stock" else engine, live, flags, source,
                                "invalid" if name == "invalid-mode" else "1", key="NOVATEX_LAYOUT")
            pdf = live/"main.pdf"
            need((p.returncode == 0) == ok == pdf.exists(), "Unexpected decoder outcome "+name)
            if name == "stock":
                expected = v.g.sha(pdf)
            elif name == "restored":
                layout_record(p.stderr)
            else:
                reason = "unsupported-mode" if name == "invalid-mode" else "source"
                need(b"NVLAYOUT " not in p.stderr and
                     ("NovaTeX layout fallback "+reason).encode() in p.stderr, "Missing fallback "+name)
            if ok:
                need(v.g.sha(pdf) == expected, "Changed replacement PDF")
            else:
                need(b"NovaTeX format rejected " in p.stderr, "Missing decoder rejection")
            results[name] = [p.returncode, expected if ok else None,
                             [s.decode() for s in p.stderr.splitlines() if b"NovaTeX " in s]]
            print(name, p.returncode, results[name][-1], flush=True)
            v.lab.reset(live)
    return results


def check(args):
    directory = args.checkpoint.resolve()
    twins = args.twins.resolve()
    info = build.verify(twins, directory)
    need(info["audit"], "Missing audit instrumentation")
    out, engine = build.native.destination(args.output), directory/"checkpoint"
    report = dict(binary=info["binary"], layout=info["layout"], link_ns=info["link_ns"], results={})
    with v.lab.lab(args, out) as (work, setup, trees):
        live = work/"current"
        for key in ("core", "math", "lua"):
            files = {"main.tex": (v.FIXTURES/f"cases/{key}.tex").read_bytes()}
            ref, original = v.measure(setup, trees, live, "main.tex", files)
            v.lab.reset(live)
            for mode in ("0", "1"):
                def execute(command, folder, env, stem, inputs):
                    flags = dict(env, NOVATEX_LAYOUT=mode)
                    sample, raw, end = v.study.execute(command, folder, flags, stem)
                    need(b"NovaTeX layout" not in raw and (b"NVLAYOUT " in raw) == (mode == "1"),
                         "Unexpected layout "+str([s for s in raw.splitlines() if b"NovaTeX" in s]))
                    if mode == "1":
                        sample["layout"] = layout_record(raw)
                    return sample, raw, end
                _, row = v.measure(dict(setup, stock=engine, executor=execute),
                                   trees, live, "main.tex", files, ref=ref)
                need(row["bytes"] == "identical" and row["evidence"] == original["evidence"],
                     "Changed startup evidence")
                report["results"][key+"-"+mode] = [row["evidence"], row["passes"],
                                                  [s.get("layout") for s in row["samples"]]]
                print(key, mode, row["bytes"], report["results"][key+"-"+mode][-1], flush=True)
                v.lab.reset(live)
        report["replace"] = replacements(work, trees.arms["B"], engine,
                                         (twins/"formats/lualatex.fmt").read_bytes(), setup["stock"])
    need(build.verify(twins, directory) == info, "Build drift")
    (out/"evidence.json").write_text(json.dumps(report, indent=1)+"\n")


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.add_argument("--checkpoint", type=Path, required=True)
    check(parser.parse_args())
