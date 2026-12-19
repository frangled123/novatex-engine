#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Separate post-mortem after a rejected empty-cache comparison. No timing credit."""
import json
from pathlib import Path

if __package__:
    from . import arena_benchmark as lab
else:
    import arena_benchmark as lab

v, g, need = lab.v, lab.g, lab.need


def run(args, inspect=None):
    out = lab.build.native.destination(args.output)
    directory, twins = args.checkpoint.resolve(), args.twins.resolve()
    identity = lab.build.verify(twins, directory)
    need(not identity["audit"], "Ordinary engine required")
    result = dict(engine=identity, rows=[], complete=False)
    try:
        with v.lab.lab(args, out) as (work, setup, trees):
            (_, _, entry, history, _), = [p for p in lab.corpus.versions(args) if p[0] == args.only]
            files = history[0][1]
            result.update(key=args.only, revision=g.corpus.revision(files))
            env, fresh = trees.arms["B"], work/"empty"
            trees.arms["B"] = dict(env, TEXMFVAR=str(fresh), TEXMFCACHE=str(fresh), XDG_CACHE_HOME=str(fresh))
            baseline = {}
            try:
                for n, arm in enumerate(("stock", "stock", "off", "stock", "stock", "off", "stock", "stock")):
                    fresh.mkdir()
                    cfg = setup if arm == "stock" else dict(setup, stock=directory/"checkpoint")
                    proof, order, evidence = lab.delivery.cache.clean(
                        cfg, lab.delivery.cache.EmptyCache(trees, fresh), work, entry, files)
                    if not n:
                        first = proof
                    g.check_warmup(first, proof)
                    generated = {p.relative_to(fresh).as_posix(): p.read_bytes() for p in fresh.rglob("*")
                                 if p.is_file() and p.suffix in (".lua", ".luc")}
                    if not n:
                        baseline = generated
                    changed = {}
                    for name in sorted(generated.keys() | baseline.keys()):
                        left, right = baseline.get(name, b""), generated.get(name, b"")
                        if left != right:
                            offset = next((i for i, (x, y) in enumerate(zip(left, right)) if x != y),
                                          min(len(left), len(right)))
                            changed[name] = [offset, left[offset:offset+1].hex(), right[offset:offset+1].hex()]
                    hashes = {name: g.sha(fresh/name) for name in generated}
                    if inspect is not None:
                        inspect(out, generated, hashes)
                    result["rows"].append(dict(arm=arm, order=order, generated=hashes, changed=changed,
                                               pdf=proof[0]["pdf_sha256"], **evidence))
                    print(n, arm, evidence["proof"][:12], list(changed), flush=True)
                    v.lab.reset(fresh)
            finally:
                trees.arms["B"] = env
        need(identity == lab.build.verify(twins, directory), "Build changed")
        result["complete"] = True
    finally:
        (out/"cold.json").write_text(json.dumps(result))


if __name__ == "__main__":
    parser = v.lab.arguments()
    for name in ("ams", "manuals", "guides", "checkpoint"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--only", required=True)
    run(parser.parse_args())
