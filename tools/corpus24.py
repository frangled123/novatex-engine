# SPDX-License-Identifier: GPL-2.0-or-later
"""Previous trajectories plus stock-only qualification of independently sourced edits."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess

if __package__:
    from . import witness_corpus as prior
else:
    import witness_corpus as prior

need = prior.need
MANIFEST = "f50f496fa9298964259ff9d27959254154a65a3216fe2897cdecbdcb6fbf8977"


def registration():
    data = prior.read(prior.DATA/"screen24.json", MANIFEST)
    names = set(data["sources"])
    need(len(names) == 44 and names == data["screen"].keys(), "Incomplete screening")
    eligible = {n for n, r in data["screen"].items() if r[0]}
    need(eligible == data["entries"].keys() | data["excluded"].keys() and
         not data["entries"].keys() & data["excluded"].keys(), "Lost inclusion decision")
    # Restore the original registration files byte for byte, before the
    # overlap check identified a duplicate and a previously screened entry.
    sources, edits = list(data["sources"].items()), data["entries"]
    batches = dict(frozen=dict(sources[:22]), supplement=dict(sources[22:]),
                   qualification=dict(technote=data["duplicate_edit"],
                                      l3news09=edits["l3news09"] | {"group": "external"},
                                      calligraphy=edits["calligraphy"]),
                   qualification2=dict(test1=edits["test1"]))
    need({k: sha256((json.dumps(v, indent=1)+"\n").encode()).hexdigest()
          for k, v in batches.items()} == data["frozen"], "Changed stock-only registration")
    for key, item in data["entries"].items():
        source = data["sources"][key]
        need(source.items() <= item.items() and item["group"] in ("external", "prescreened")
             and item["entry"] == "review-"+key+".tex" and len(item["edits"]) == 3, "Changed selection")
        rows = data["qualified"][key]
        need(rows[0][:3] == data["screen"][key] and len(rows) == len({r[2] for r in rows}) ==
             len({r[3] for r in rows}) == 4 and all(min(r[:2]) > 0 for r in rows), "Unqualified revision")
    return data


def originals(args, lab):
    """No candidate invocation or write to a registered source."""
    if __package__:
        from . import verify_delivery as delivery, delivery_benchmark as benchmark
    else:
        import verify_delivery as delivery
        import delivery_benchmark as benchmark
    roots, data = prior.locations(args), registration()
    out = args.output.resolve()
    out.mkdir()
    results = {}
    with lab.lab(args, out) as (work, setup, trees):
        if args.cache_pair:
            need(len(args.only or []) == 1, "Select one original")
            delivery.cache_pair(work, setup, trees, args, results)
            (out/"originals.json").write_text(json.dumps(results, indent=1)+"\n")
            return
        live = work/"current"
        for key, source in data["sources"].items():
            if args.only and key not in args.only:
                continue
            entry = "review-"+key+".tex"
            files = {entry: prior.content(roots, source)}
            files.update({k: prior.content(roots, v) for k, v in source.get("includes", {}).items()})
            try:
                _, row = delivery.v.measure(setup, trees, live, entry, files)
                results[key] = [row["pages"], row["passes"], row["visual"]]
            except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as exc:
                results[key] = [0, benchmark.old.verify.diagnosis(exc, live, Path(entry).stem)]
                log = live/Path(entry).with_suffix(".log")
                if log.is_file():
                    (out/(key+".log")).write_bytes(log.read_bytes())
            finally:
                if live.exists():
                    lab.reset(live)
            (out/"stock.json").write_text(json.dumps(results))
            expected = data["screen"][key]
            need(results[key] == (expected if expected[0] else expected[:2]), "Changed screen "+key)
    need(set(results) == set(args.only or data["sources"]), "Incomplete stock screen")


def versions(args):
    seen = set()
    for project in prior.versions(args):
        key, _, entry, steps, _ = project
        seen.add(sha256(steps[0][1][entry]).hexdigest())
        yield project
    need(len(seen) == 71, "Previous cohort changed")
    roots = prior.locations(args)
    data = registration()
    for key, item in data["entries"].items():
        need(item["digest"] not in seen, "Duplicate source")
        seen.add(item["digest"])
        steps = prior.history(roots, item, data["qualified"][key])
        yield key, item["group"], item["entry"], steps, steps


if __name__ == "__main__":
    if __package__:
        from . import verify_adaptive24
    else:
        import verify_adaptive24
    parser = verify_adaptive24.arguments()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--screen", action="store_true")
    mode.add_argument("--cache-pair", action="store_true")
    options = parser.parse_args()
    if options.screen or options.cache_pair:
        originals(options, verify_adaptive24.v.lab)
    else:
        verify_adaptive24.audit(options, versions)
