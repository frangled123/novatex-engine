#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Linux diagnostic only. Separate executable symbols, shared objects and missing samples."""
from bisect import bisect_right
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

if __package__:
    from . import vthree_trials as panel
else:
    import vthree_trials as panel

history = panel.history
control, need, v = history.control, history.need, history.v
native = history.build.kernel.native
ARMS = ("stock", "withdraw", "run")
KEYS = panel.prior.SETS["main"]
REPEAT = panel.prior.SETS["repeat"]
PINS = {
    False: "936412eb55bca1678c23d8ffbfd1aa6f8f94cb0f7bb003d206168dbf0e841c86",
    True: "1d453df4421a72953fedb27d20d26dcad96abdd7ba12c7f0ee136ed8d1d9f614",
}


def library(binary):
    libs = subprocess.check_output(["ldd", binary], text=True)
    path = Path(re.search(r"libc\.so\.6 => (\S+)", libs)[1])
    text = subprocess.check_output(["readelf", "-wf", path], text=True)
    regions = {int(a, 16): int(b, 16) for a, b in re.findall(r" pc=([0-9a-f]+)\.\.([0-9a-f]+)", text)}
    need(regions, "No unwind table")
    return native.sha(path), regions


def resolved(raw, frames):
    # Require exact entry and an unwind range. Do not assign padding to the
    # nearest export. Keep aliases sharing the same entry point together.
    line, = [s for s in raw.splitlines() if s.startswith(b"NVLIB31 ")]
    starts = {}
    for item in line.decode().split()[1:]:
        name, offset = item.split("=")
        address = int(offset, 16)
        if address in frames:
            starts.setdefault(address, set()).add(name)
    return [(a, frames[a], "+".join(sorted(names))) for a, names in starts.items()]


def symbols(binary):
    data = subprocess.check_output(["nm", "-n", "-S", "--defined-only", binary], text=True)
    table = sorted((int(a, 16), int(b, 16), name) for line in data.splitlines()
                   if len(parts := line.split()) == 4 for a, b, kind, name in [parts]
                   if kind in "TtWw" and int(b, 16))
    return [a for a, _, _ in table], table


def decode(raw, lookup, frames=None):
    line, = [line for line in raw.splitlines() if line.startswith(b"NVPC31 ")]
    _, cpu, rss, n, *pcs = line.decode().split()
    need(0 < int(n) == len(pcs) < 65536 and int(cpu) > 0 and int(rss) >= 0, "Lost CPU samples")
    starts, table = lookup
    counts = Counter()
    ranges = resolved(raw, frames) if frames else []
    for pc in pcs:
        if frames and pc.startswith("libc.so.6/@"):
            offset = int(pc.split("@")[1], 16)
            found = [name for a, b, name in ranges if a <= offset < b]
            name = "libc.so.6/"+(found[0] if len(found) == 1 else "?")
        elif pc == "?" or "/" in pc:
            need(pc == "?" or re.fullmatch(r"[\w.+-]+/[\w.?@+-]+", pc), "Unexpected library name")
            name = pc
        else:
            offset = int(pc, 16)
            i = bisect_right(starts, offset)-1
            a, size, leaf = table[i]
            name = "engine/"+(leaf if i >= 0 and offset < a+size else "?")
        counts[name] += 1
    return [int(cpu), int(rss), int(n)], counts


def run(args):
    root = args.checkpoint.resolve()
    twins = args.twins.resolve()
    info = history.build.kernel.verify(twins, root, history.build)
    need(info["binary"] == history.BINARY and not info["audit"], "Incorrect kernel")
    out = args.output.resolve()
    out.mkdir(exist_ok=args.resume)
    source = history.build.kernel.ROOT/"engine/v3sample.c"
    code = source.read_bytes()
    if not args.libc:
        code = re.sub(br"^#ifdef NV31_LIBC\n.*?^#endif\n", b"", code, flags=re.S | re.M)
    flags = ["-DNV31_LIBC"] if args.libc else []
    probe = out/"sample.so"
    subprocess.run(["gcc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
                    *flags, source, "-ldl", "-o", probe], check=True)
    items = {spec[0]: spec for spec in history.inputs(args)}
    with v.lab.lab(args, out) as (work, setup, trees):
        live = work/"current"
        need(native.sha(setup["stock"]) == info["erased"], "Different stock")
        index = {exe: symbols(exe) for exe in (root/"checkpoint", setup["stock"])}
        libc, frames = library(setup["stock"]) if args.libc else (None, None)
        if args.libc:
            need(library(root/"checkpoint")[0] == libc, "Different C libraries")
        for key in (REPEAT if args.libc else KEYS):
            path = out/(key+".json")
            _, _, entry, steps, _, old = items[key]
            files = steps[0][1]
            row = dict(binary=info["binary"], reference=info["erased"], source=sha256(code).hexdigest(),
                       probe=native.sha(probe), key=key, revision=old["audit"][0][1])
            if libc:
                row["libc"] = libc
            if path.exists():
                prior = json.loads(path.read_bytes())
                need(args.resume and all(prior[k] == value for k, value in row.items()), "Different diagnostic")
                validate(prior, key)
                continue
            warm, _ = v.measure(setup, trees, live, entry, files)
            v.lab.reset(live)
            ref, original = v.measure(setup, trees, live, entry, files)
            v.g.check_warmup(warm, ref)
            v.lab.reset(live)
            need(original["revision"] == row["revision"] and original["visual"] == old["controls"][0][1][4],
                 "Unregistered input")
            row.update(passes=original["passes"], pdf=original["pdf_sha256"], evidence=original["evidence"])
            for arm in ARMS:
                binary = setup["stock"] if arm == "stock" else root/"checkpoint"
                samples, leaves = [], Counter()

                def execute(cmd, folder, env, stem, inputs):
                    need(not env.get("LD_PRELOAD"), "Pre-existing preload")
                    flags = dict(env | panel.DIRECT[arm], LD_PRELOAD=str(probe))
                    sample, raw, end = v.study.execute(cmd, folder, flags, stem)
                    need(b"NovaTeX " not in raw, "Unexpected fallback")
                    receipt, counts = decode(raw, index[binary], frames)
                    samples.append(receipt)
                    leaves.update(counts)
                    return sample, raw, end

                config = dict(setup, exact=True, stock=binary, executor=execute)
                _, result = v.measure(config, trees, live, entry, files, ref=ref)
                need(result["bytes"] == "identical" and result["evidence"] == row["evidence"] and
                     result["passes"] == row["passes"], "Probe changed delivery")
                row[arm] = dict(samples=samples, leaves=leaves)
                v.lab.reset(live)
            validate(row, key)
            history.save(path, row)
            print(key, [sum(row[k]["leaves"].values()) for k in ARMS], flush=True)
    need(history.build.kernel.verify(twins, root, history.build) == info, "Build drift")


def validate(row, key):
    need(row["binary"] == history.BINARY and key == row["key"] and
         all(re.fullmatch("[0-9a-f]{64}", row[k]) for k in
             ("reference", "pdf", "evidence", "source", "probe", "revision")), "Wrong sample identity")
    for arm in ARMS:
        values = row[arm]
        need(len(values["samples"]) == row["passes"] > 0 and
             all(cpu > 0 and rss >= 0 and 0 < n < 65536 for cpu, rss, n in values["samples"]) and
             all(leaf == "?" or re.fullmatch(r"[\w.+-]+/[\w.+?@-]+", leaf) for leaf in values["leaves"]) and
             all(type(n) is int and n > 0 for n in values["leaves"].values()) and
             sum(values["leaves"].values()) == sum(r[2] for r in values["samples"]), "Lost samples")


def summarize(data):
    extended = "libc" in next(iter(data.values()))
    need(list(data) == list(REPEAT if extended else KEYS), "Changed profile panel")
    for field in ("binary", "reference", "source", "probe", "libc"):
        need(len({r.get(field) for r in data.values()}) == 1, "Mixed diagnostic builds")
    previous = history.held.source.read(history.held.BASE/"audit.json", history.old.AUDIT)
    code = (history.build.kernel.ROOT/"engine/v3sample.c").read_bytes()
    if not extended:
        code = re.sub(br"^#ifdef NV31_LIBC\n.*?^#endif\n", b"", code, flags=re.S | re.M)
    reference = json.loads((history.BASE/"ordinary.json").read_bytes())["reference"]
    for key, row in data.items():
        validate(row, key)
        need(row["revision"] == previous["cases"][key]["audit"][0][1] and
             row["reference"] == reference and row["source"] == sha256(code).hexdigest() and
             row["passes"] == len(previous["cases"][key]["controls"][0][1][2]), "Changed project")
    for arm in ARMS:
        totals = Counter()
        for row in data.values():
            totals.update(row[arm]["leaves"])
        images = Counter()
        for name, count in totals.items():
            images[name.split("/")[0]] += count
        print(arm, sum(totals.values()), dict(images), totals.most_common(20))


def review():
    p = argparse.ArgumentParser()
    p.add_argument("path", type=Path)
    p.add_argument("--source", type=Path)
    p.add_argument("--libc", action="store_true")
    p.add_argument("--trial", action="store_true")
    args = p.parse_args(sys.argv[2:])
    if args.source:
        keys = REPEAT if args.libc else KEYS
        need(args.trial and not args.path.exists() and
             sorted(p.stem for p in args.source.glob("*.json")) == sorted(keys), "Wrong shards or destination")
        data = {k: json.loads((args.source/(k+".json")).read_bytes()) for k in keys}
    else:
        data = (json.loads(args.path.read_bytes()) if args.trial else
                history.held.source.read(args.path, PINS[args.libc]))
    need(data and all(("libc" in row) == args.libc for row in data.values()), "Different diagnostic")
    summarize(data)
    if args.source:
        history.save(args.path, data)


if __name__ == "__main__":
    if sys.argv[1:2] == ["review"]:
        review()
    else:
        p = v.lab.arguments()
        for key in ("guides", "pictures", "ams", "manuals", "checkpoint"):
            p.add_argument("--"+key, type=Path, required=True)
        p.add_argument("--resume", action="store_true")
        p.add_argument("--libc", action="store_true")
        run(p.parse_args())
