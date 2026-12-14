# SPDX-License-Identifier: GPL-2.0-or-later
"""Within-host, paired, descriptive ARM64 and emulated x64 measurements."""

import json
from pathlib import Path
from statistics import median

if __package__:
    from . import bench, bench_edits as edits, build_twins as native, check_twins
else:
    import bench
    import bench_edits as edits
    import build_twins as native
    import check_twins

ARCHES = ("arm64", "x64")
PHASES = ("first", "retained", "clean")


def comparable(records):
    a, b = (records[key] for key in ARCHES)
    if (a["upstream"] != b["upstream"] or a["texmf_cnf_sha256"] != b["texmf_cnf_sha256"]
            or a["flags"] != b["flags"] or a["clang_version"] != b["clang_version"]):
        raise RuntimeError("Incomparable Windows builds")
    for key, mode in zip(ARCHES, ("native", "emulated")):
        process = records[key]["processes"]["reference"]
        if (process["host"], process["pe"], process["machine"], process["mode"]) != (
                "arm64", key, key, mode):
            raise RuntimeError("Wrong process on the ARM64 host")


def normalized_inputs(folder, fmt, cache, digest):
    reads = [(folder / line[6:]).resolve() for line in
             (folder / "main.fls").read_text(errors="replace").splitlines()
             if line.startswith("INPUT ")]
    if {p for p in reads if p.suffix == ".fmt"} != {fmt.resolve()}:
        raise RuntimeError("Unexpected format path")
    fonts = [p for p in reads if p.name == "lmroman10-regular.luc"]
    if not fonts or not all(p.is_relative_to(cache.resolve()) for p in fonts):
        raise RuntimeError("Expected a private Latin Modern cache")
    manifest = bench.measurements.tex_inputs(folder)
    formats = [entry for entry in manifest["files"] if entry["kind"] == "format"]
    if len(formats) != 1 or formats[0]["sha256"] != digest:
        raise RuntimeError("Stale format")
    # A fresh dump per architecture. All other file identities, bytes and
    # read order must agree. Never compare the dump bytes as a speed metric.
    formats[0]["sha256"] = "per-architecture"
    return bench.measurements.digest(manifest)


def sample(root, config, reverse, manifests):
    engine, record, settings = config
    root.mkdir()
    cache = root / "cache"
    cache.mkdir()
    bench.ENV.update(settings)
    for key in ("TEXMFVAR", "TEXMFCACHE", "XDG_CACHE_HOME"):
        bench.ENV[key] = cache.as_posix()
    fmt = Path(settings["TEXFORMATS"]) / "lualatex.fmt"
    if native.sha(Path(engine[0])) != record["binaries"]["reference"]:
        raise RuntimeError("Wrong executable")
    (_, seed, files), (step, changed, names) = edits.select_history("last")
    first = edits.stage(root, "seed", seed, files)["retained"]
    order = ["retained", "clean"] if not reverse else ["clean", "retained"]
    rows = {}

    def measure(name, folder, sources):
        row = rows[name] = edits.build(engine, folder, 120)
        failures = edits.check_build(row, edits.identify(sources)["revision"], [3, 3])
        if failures or not row["peak_rss_kib"]:
            raise RuntimeError(f"Invalid {name} observation {failures}")
        row["manifest_sha256"] = bench.measurements.register_inputs(folder, manifests)
        row["comparable_inputs"] = normalized_inputs(folder, fmt, cache, record["format_sha256"])

    measure("first", first, seed)
    folders = edits.stage(root, step, changed, names)
    for key in order:
        measure(key, folders[key], changed)
    if (rows["first"]["aux_before"] or rows["clean"]["aux_before"]
            or rows["retained"]["aux_before"] != rows["first"]["aux"]
            or rows["retained"]["pages"] == rows["first"]["pages"]
            or bench.differences(rows["retained"], rows["clean"])):
        raise RuntimeError("Stale edit or auxiliary state")
    check_twins.check_pair(rows["clean"], rows["retained"], manifests, record["format_sha256"])
    return dict(order=["first", *order], builds=rows)


def distribution(rows):
    summary = {}
    for field in ("ms", "first_pass_ms", "peak_rss_kib"):
        values = [r[field] for r in rows]
        center = median(values)
        summary[field] = dict(median=round(center, 3), min=min(values), max=max(values),
                              mad=round(median(abs(x - center) for x in values), 3))
    return summary


def run(root, engines):
    records = {arch: config[1] for arch, config in engines.items()}
    comparable(records)
    report = dict(dpi=120, runs=[], manifests={}, summary={}, checked=False,
                  flags=records["arm64"]["flags"], clang=records["arm64"]["clang_version"],
                  formats={k: v["format_sha256"] for k, v in records.items()})
    try:
        for i in range(4):
            order = ARCHES[::-1] if i % 2 else ARCHES
            group = {"order": order}
            for arch in order:
                group[arch] = sample(root / f"pair-{i}-{arch}", engines[arch], i >= 2, report["manifests"])
                rows = group[arch]["builds"]
                print("Windows trial", i, arch, group[arch]["order"],
                      {k: [v["passes"], v["ms"], v["first_pass_ms"], v["peak_rss_kib"]]
                       for k, v in rows.items()}, flush=True)
            for phase in PHASES:
                a, b = (group[arch]["builds"][phase] for arch in ARCHES)
                if (bench.differences(a, b) or a["references"] != b["references"]
                        or any(a[k] != b[k] for k in ("revision", "passes", "comparable_inputs"))):
                    raise RuntimeError("Different results between ARM64 and emulated x64 " + phase)
            report["runs"].append(group)
        for arch in ARCHES:
            for phase in PHASES:
                key = arch + "-" + phase
                data = distribution([g[arch]["builds"][phase] for g in report["runs"]])
                report["summary"][key] = data
                print("Windows distribution", key, json.dumps(data), flush=True)
        report["checked"] = True
    finally:
        bench.save_report(report, root / "same-host.json")
    print("Windows exploratory pairs", len(report["runs"]), native.sha(root / "same-host.json"),
          "private font cache per trial, OS cache uncontrolled, no speed claim", flush=True)
