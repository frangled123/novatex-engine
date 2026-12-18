#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the actual loader with a private format and require exact delivery."""
import gzip
import json
import os
from pathlib import Path
import tempfile

if __package__:
    from . import verify_arena as arena
else:
    import verify_arena as arena

v, build, need = arena.v, arena.build, arena.need
FLAG = "NOVATEX_INFLATE"


def decode(raw):
    line, = [s for s in raw.splitlines() if s.startswith(b"NVINFLATE ")]
    packed, cursor, calls, swapped = map(int, line.split()[1:])
    need(b"NovaTeX format" not in raw and 0 < packed <= 32 << 20 and
         0 < swapped <= cursor <= 128 << 20 and 0 < calls <= cursor, "Changed format account")
    return [packed, cursor, calls, swapped]


def damaged(work, env, stock, engine, original):
    payload = gzip.decompress(original)
    crc = bytearray(original)
    crc[-8] ^= 1
    cases = (("invalid", original, b"unsupported-mode"),
             ("bad-crc", crc, b"gzip-integrity"),
             ("short-stream", gzip.compress(payload[:-4]), b"read-bounds"),
             ("extra-word", gzip.compress(payload + bytes(4)), b"unconsumed-data"),
             ("transparent", payload, b"not-gzip"),
             ("members", gzip.compress(payload[:64])+gzip.compress(payload[64:]),
              b"multiple-members-or-trailer"),
             ("short-last", gzip.compress(payload[:-64])+gzip.compress(payload[-64:]),
              b"insufficient-space"))
    source = br"\documentclass{article}\begin{document}Loader.\end{document}"
    expected = None
    report = {}
    with tempfile.TemporaryDirectory(dir=work) as root:
        path = Path(root)/"lualatex.fmt"
        for name, contents, why in (("original", original, None), *cases, ("updated", original, None)):
            path.write_bytes(contents)
            os.utime(path, (1234567890, 1234567890))
            # Keep the same absolute path for PDF identities and discard all
            # auxiliary files between controls.
            cwd = work/"private"
            cwd.mkdir()
            cfg = dict(env, TEXFORMATS=root)
            proc = v.common.invoke(stock if name == "original" else engine, cwd, cfg, source,
                                   "invalid" if name == "invalid" else "1", key=FLAG)
            pdf = cwd/"main.pdf"
            if name in ("bad-crc", "short-stream", "extra-word"):
                need(proc.returncode != 0 and not pdf.exists() and
                     b"NovaTeX format rejected "+why in proc.stderr, "Damaged format accepted: "+name)
            else:
                need(proc.returncode == 0 and pdf.exists(), "Missing delivery: "+name)
                expected = expected or v.g.sha(pdf)
                need(expected == v.g.sha(pdf), "Changed format result: "+name)
                if why:
                    need(b"NovaTeX format fallback "+why in proc.stderr and b"NVINFLATE " not in proc.stderr,
                         "Missing ordinary-loader fallback")
                elif name == "updated":
                    decode(proc.stderr)
            report[name] = [proc.returncode, why.decode() if why else None,
                            v.g.sha(pdf) if pdf.exists() else None]
            print(name, report[name], flush=True)
            v.lab.reset(cwd)
    return report


def run(args):
    twins, directory = args.twins.resolve(), args.checkpoint.resolve()
    info = build.verify(twins, directory)
    need(info["audit"], "Use an audit binary")
    out = build.native.destination(args.output)
    engine = directory/"checkpoint"
    fmt = twins/"formats/lualatex.fmt"
    packed = fmt.read_bytes()
    lengths = [len(packed), len(gzip.decompress(packed))]
    report = dict(build=info, results={}, complete=False)
    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            live = work/"current"
            need(v.g.sha(fmt) == setup["format"], "Unexpected format")
            for key in ("core", "math", "lua"):
                files = {"main.tex": (v.FIXTURES/f"cases/{key}.tex").read_bytes()}
                ref, stock = v.measure(setup, trees, live, "main.tex", files)
                v.lab.reset(live)
                for mode in ("default", "0", "1", "joint"):
                    evidence = []
                    def execute(command, folder, env, stem, inputs):
                        enable = mode in ("1", "joint")
                        flags = {} if mode == "default" else {FLAG: "1" if enable else mode}
                        if mode == "joint":
                            flags[arena.previous.FLAG] = "1"
                        sample, raw, end = v.study.execute(command, folder, env | flags, stem)
                        need(b"NovaTeX format" not in raw
                             and (b"NVINFLATE " in raw) == enable and
                             (b"NVARENA " in raw) == (mode == "joint"), "Bad switch "+mode+" "+str(
                                 [r for r in raw.splitlines() if b"NovaTeX" in r or b"NVINFLATE" in r]))
                        if mode == "joint":
                            arena.decode(raw)
                        if enable:
                            values = decode(raw)
                            need(values[:2] == lengths, "Incomplete decompression")
                            evidence.append(values)
                        return sample, raw, end
                    _, row = v.measure(dict(setup, stock=engine, executor=execute),
                                       trees, live, "main.tex", files, ref=ref)
                    need(row["bytes"] == "identical" and row["evidence"] == stock["evidence"],
                         "Changed startup evidence")
                    report["results"][key+"-"+mode] = [row["evidence"], row["passes"], evidence]
                    v.lab.reset(live)
                    print(key, mode, row["bytes"], evidence, flush=True)
            report["damage"] = damaged(work, trees.arms["B"], setup["stock"], engine, packed)
        need(info == build.verify(twins, directory), "Build drift")
        report["complete"] = True
    finally:
        (out/"inflate.json").write_text(json.dumps(report))


if __name__ == "__main__":
    parser = v.lab.arguments()
    parser.add_argument("--checkpoint", type=Path, required=True)
    run(parser.parse_args())
