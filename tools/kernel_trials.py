#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Run native kernel comparisons through the existing delivery protocol."""
from hashlib import sha256
import json
from pathlib import Path
import platform
from statistics import mean

if __package__:
    from . import final25 as f, verify_kernel as probe
else:
    import final25 as f
    import verify_kernel as probe

bench, need, build = f.bench, f.need, probe.build
POLICIES = ("ABfixedNew", "ABautoNew")
BINARY = "2145f436b68ba27f2f8e20866edc40a1b90d51f4d756022a4d6abb8d86940351"
SETS = {"main": ("logbook", "tide", "lua-tinyyaml", "active", "test1"),
        "repeat": ("logbook", "tide"), "empty": ("tide", "caption")}
DIRECT = {"stock": {}, "off": {}, "ZL": f.study.flags("ZL"), "NL": f.study.flags("NL"),
          "NLUF": f.study.flags("NLUF"), "bulk": bench.BULK, "withdraw": bench.BULK,
          "pool": probe.POOL}


class Fresh(bench.Fresh):
    def __init__(self, flags):
        self.flags, self.history = flags, []

    def __call__(self, *args):
        sample, raw, end = super().__call__(*args)
        need(not any(tag in raw for tag in (b"NVPOOL ", b"NVSTREAM ", b"NVSTORE ", b"NVPLAN ",
                                             b"NVRUN ", b"NVPC31 ", b"NovaTeX ")),
             "Probe or engine fallback")
        return sample, raw, end


class Session(bench.audit.ENGINE):
    native = {k: v for k, v in probe.POOL.items() if k != "NOVATEX_BOOT"}

    def __call__(self, *args):
        sample, raw, end = super().__call__(*args)
        need(b"NovaTeX pool fallback" not in raw and (b"NVPOOL " in raw) ==
             (self.audit and sample["candidate"]), "Unexpected slab path")
        return sample, raw, end


def header(label, direct=DIRECT, binary=BINARY, *, policies=POLICIES, profile=None, account_wall=False,
           predecessor=None):
    _, version = f.registration()
    info = f.header("empty" if label == "empty" else "repeat" if label == "repeat" else "main", version)
    info["builds"]["kernel"] = binary
    if predecessor:
        digest, arms = predecessor
        need(set(arms) <= direct.keys() and len(arms) == len(set(arms)), "Unregistered prior arms")
        info["builds"]["predecessor"] = digest
        info["predecessor_arms"] = list(arms)
    info.update(series=label, arms=[*direct, *policies], switches=direct)
    if profile:
        info.update(validation=profile.SOURCES)
    if account_wall:
        info.update(account_wall=True)
    return info


def execute(args, *, direct=DIRECT, sets=SETS, binary=BINARY, session=Session, extension=None,
            policies=POLICIES, profile=None, account_wall=False, predecessor=None, prior_module=None):
    twins, out = args.twins.resolve(), args.output.resolve()
    engines = tuple(p.resolve() for p in (args.previous, args.checkpoint, args.bulk, args.kernel))
    expected = header(args.series, direct, binary, policies=policies, profile=profile,
                      account_wall=account_wall, predecessor=predecessor)
    need(set(direct) == set(DIRECT) or extension or profile, "Unregistered intervention")

    def verify():
        ids = bench.identities(twins, engines[:3])
        if predecessor:
            previous = build.verify(twins, args.predecessor.resolve(), prior_module)
            need(not previous["audit"] and previous["erased"] == ids["stock"] and
                 previous["ledger"] == ids["ledger"], "Foreign prior build")
            ids["predecessor"] = previous["binary"]
        if profile:
            need(engines[-1] == engines[2] and policies == bench.POLICY + POLICIES,
                 "Window comparison needs identical native engines")
            current = profile.verify(twins, engines[-1])
        else:
            current = build.verify(twins, engines[-1], extension)
        need(not current["audit"] and ids["ledger"] == current["ledger"] and
             ids["stock"] == current["erased"] and dict(ids, kernel=current["binary"]) == expected["builds"],
             "Different engines")

    def start(arm, stack, setup, engines):
        if arm in direct:
            if predecessor and arm in predecessor[1]:
                return args.predecessor.resolve(), Fresh(direct[arm])
            pos = {"ZL": 0, "NL": 1, "NLUF": 1, "bulk": 2}.get(arm, 3)
            return engines[pos], Fresh(direct[arm])
        if arm in bench.POLICY:
            return bench.start(arm, stack, setup, engines)
        need(arm in POLICIES, "Unknown policy")
        runner = session(engines[-1], setup["stock"], adapt=arm == POLICIES[1])
        return engines[-1], stack.enter_context(runner)

    verify()
    out.mkdir(exist_ok=args.resume)
    items = {r[0]: (i, r) for i, r in enumerate(bench.audit.versions(args))}
    proof = f.read(f.DATA/"round25/audit25.json", "audit", False)
    with bench.m.v.lab.lab(args, out) as (work, setup, trees):
        setup = dict(setup, account_wall=account_wall)
        need(build.native.sha(setup["stock"]) == expected["builds"]["stock"] and
             expected["host"] == [platform.system(), platform.machine(), platform.release()] and
             expected["trees"] == list(trees.indexes) and expected["format"] == setup["format"], "Host drift")
        for key in sets[args.series]:
            path = out/(key+".json")
            if not path.exists():
                f.study.measure(work, setup, trees, engines, items[key], expected, path, start, bench.capture)
            case = proof["cases"][key]
            group = f.pack(f.check.read(path), case, expected, direct)
            need(group["id"] == key, "Different project")
            f.validate_group(group, case, expected, direct, policies)
    verify()


def check(data, label, cases, info, keys, policies=POLICIES):
    need({k: v for k, v in data.items() if k != "groups"} == info and info["series"] == label and
         tuple(g["id"] for g in data["groups"]) == keys and len({g["raw"] for g in data["groups"]}) == len(keys),
         "Wrong kernel, schedule or projects")
    for g in data["groups"]:
        f.validate_group(g, cases[g["id"]], info, info["switches"], policies)


def budgets(data):
    """Partition request time. Guards are already in launches. Setup and close are per session."""
    out = {arm: dict(open_close=0, launches=0, publish=0, other_delivery=0, verification_and_driver=0)
           for arm in data["arms"]}
    for g in data["groups"]:
        receipts = iter(zip(g["rounds"], g["request_ns"], strict=True))
        for block in g["blocks"]:
            for arm, times in zip(data["arms"], block["costs"], strict=True):
                out[arm]["open_close"] += sum(times)
            for step in block["steps"]:
                for row in step:
                    (timers, _, _), elapsed = next(receipts)
                    arm, _, duration = row[:3]
                    launched = sum(timers)
                    need(launched + row[8] <= duration <= elapsed, "Overlapping clocks")
                    out[arm]["launches"] += launched
                    out[arm]["publish"] += row[8]
                    out[arm]["other_delivery"] += duration-launched-row[8]
                    out[arm]["verification_and_driver"] += elapsed-duration
    return out


def summarize(data, new="pool", comparisons=(), policies=POLICIES):
    groups, arms, direct = data["groups"], data["arms"], data["switches"]
    cold = data["cold"]
    costs = f.costs(groups, arms, direct, policies)
    cpu = {a: [] for a in direct}
    for g in groups:
        usage = iter(g["usage"])
        for block in g["blocks"]:
            sums = dict.fromkeys(direct, 0)
            for step in block["steps"]:
                for r in step:
                    if r[0] in direct:
                        sums[r[0]] += sum(x[0] for x in next(usage))
            for a in sums:
                cpu[a].append(sums[a])
    out = dict(pairs=f.results.pairs(data), costs=costs, cpu_ms={a: mean(x)/1000 for a, x in cpu.items()},
               deliveries=sum(len(g["rounds"]) for g in groups),
               passes=sum(len(r[0]) for g in groups for r in g["rounds"]),
               identical=sum(r[1] == "=" for g in groups for b in g["blocks"] for s in b["steps"] for r in s))
    if data.get("account_wall"):
        out["budget_ns"] = budgets(data)
    for name, phases in f.check.PHASES.items():
        sample = [g for g in groups if name != "tail" or g["id"] in bench.TAIL]
        if not sample or cold and name != "first":
            continue
        table = out[name] = f.comparison(sample, arms, "stock", arms, phases, cold)
        controls = (("withdraw", new), ("bulk", new)) if new else ()
        for before, after in (*controls, policies[-2:], *comparisons):
            table[after+"-"+before] = f.comparison(sample, arms, before, [after], phases, cold)[after]
    return out


def review(folder, pins, source=None, *, direct=DIRECT, sets=SETS, binary=BINARY,
           policies=POLICIES, profile=None, account_wall=False, predecessor=None, driver=False, **opts):
    if source:
        need(pins is None, "Export to a new trial folder")
        folder.mkdir()
    cases = f.read(f.DATA/"round25/audit25.json", "audit", False)["cases"]
    seen, output = set(), {}
    for label, keys in sets.items():
        info = header(label, direct, binary, policies=policies, profile=profile,
                      account_wall=account_wall, predecessor=predecessor)
        path = folder/(label+".json")
        if source:
            base = source/label
            need(sorted(p.stem for p in base.glob("*.json")) == sorted(keys), "Missing or extra shards")
            groups = [f.pack(f.check.read(base/(k+".json")), cases[k], info, direct) for k in keys]
            data = dict(info, groups=groups)
            check(data, label, cases, info, keys, policies)
            f.results.save(path, data)
        if pins is not None:
            need(sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == pins[label], "Not frozen")
        data = f.check.read(path)
        check(data, label, cases, info, keys, policies)
        for g in data["groups"]:
            need(g["raw"] not in seen, "Repeated timing")
            seen.add(g["raw"])
        output[label] = summarize(data, policies=policies, **opts)
        if driver:
            from copy import deepcopy
            groups = deepcopy(data["groups"])
            for group in groups:
                ordered = (row for block in group["blocks"] for step in block["steps"] for row in step)
                for row, wall in zip(ordered, group["request_ns"], strict=True):
                    row[2] = wall
            output[label]["requests"] = {
                phase: f.comparison(groups, info["arms"], "stock", info["arms"], phases, info["cold"])
                for phase, phases in f.check.PHASES.items()
                if phase == "first" or (not info["cold"] and phase in ("session", "sustained"))}
        if (profile or account_wall) and label == "main":
            for flag in (False, True):
                sample = [g for g in data["groups"] if flag == any(
                    p[0] == "B" for step in cases[g["id"]]["audit"] for p in step[5])]
                output[label]["with_body" if flag else "without_body"] = dict(
                    keys=[g["id"] for g in sample], costs=f.costs(sample, info["arms"], direct, policies),
                    **{a+"-"+b: f.comparison(sample, info["arms"], b, [a], f.check.PHASES["session"], False)[a]
                       for b, a in (*opts["comparisons"], policies[-2:])})
    print(json.dumps(output, separators=(",", ":")))


def arguments(sets=SETS):
    p = f.study.arguments()
    p.add_argument("--bulk", type=Path, required=True)
    p.add_argument("--kernel", type=Path, required=True)
    p.add_argument("--series", choices=sets, required=True)
    return p


if __name__ == "__main__":
    execute(arguments().parse_args())
