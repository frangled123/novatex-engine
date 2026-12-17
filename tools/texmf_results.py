# SPDX-License-Identifier: GPL-2.0-or-later
"""The round-15 schedule and decision rule, independent of TeX and the host OS."""

import random
from statistics import mean, median

ARMS = ("A", "A2", "R", "B", "C")
PAIRS = (("A", "A2"), ("A", "R"), ("R", "B"), ("A", "B"), ("B", "C"), ("A", "C"))


def orders(batch):
    rng = random.Random(150064+batch*100)
    base = list(ARMS)
    rng.shuffle(base)
    shifts = list(range(5))*2
    rng.shuffle(shifts)
    rows = []
    for offset in shifts:
        seq = base[offset:]+base[:offset]
        rows.append([seq, seq[::-1]])
    return rows


def screen(rows, mismatch):
    """rows[project][round][mode] = two complete wall times."""
    info = []
    for i in (0, 1):
        valid = [trials for trials in rows if len(trials) == 2 and
                 all(all(k in t for k in ARMS[:4]) for t in trials)]
        if not valid:
            return False, []

        def ratios(a, b, absolute=False):
            return [median((abs(d) if absolute else d) for d in
                           ((t[a][i]-t[b][i])/t[a][i] for t in trials)) for trials in valid]

        ab, rb = ratios("A", "B"), ratios("R", "B")
        noise = mean(ratios("A", "A2", True))
        wins = sum(x > 0 and y > 0 for x, y in zip(ab, rb))
        passed = (not mismatch and len(valid) >= 7 and 3*wins >= 2*len(valid)
                  and min(mean(ab), mean(rb)) > max(.05, 2*noise))
        info.append([len(valid), wins, mean(ab), mean(rb), noise, passed])
    return all(r[-1] for r in info), info


def quantile(values, p):
    v = sorted(values)
    x = (len(v)-1)*p
    i = int(x)
    return v[i] + (x-i)*(v[min(i+1, len(v)-1)]-v[i])


def interval(medians, n=10000):
    # One unit per project. Never bootstrap passes or repeated observations.
    rng = random.Random(150065)
    means = [sum(rng.choices(medians, k=len(medians)))/len(medians) for _ in range(n)]
    return [quantile(means, p) for p in (.025, .975)]


def comparison(blocks, a, b, revision):
    by_id, relative, pairs, peaks, noise = [], [], [], [], []
    for key, runs in blocks.items():
        if not all(a in t and b in t for t in runs):
            continue
        diffs, ratios, memory = [], [], []
        for j, t in enumerate(runs):
            x, y = t[a][revision], t[b][revision]
            delta = (x[0]-y[0])/1e6
            pairs.append((delta, key, j+1))
            diffs.append(delta)
            ratios.append(100*(x[0]-y[0])/x[0])
            memory.append(max(s[1] for s in y[2:])-max(s[1] for s in x[2:]))
        by_id.append(median(diffs))
        relative.append(median(ratios))
        noise.append(median(map(abs, ratios)))
        peaks.append(median(memory))
    diffs = [p[0] for p in pairs]
    return dict(projects=len(by_id), pairs=len(pairs), ms=mean(by_id), ci=interval(by_id),
                percent=mean(relative), percent_ci=interval(relative), abs_percent=mean(noise),
                delta_rss_kib=mean(peaks), slower=sum(d < 0 for d in diffs), worst=min(pairs),
                p50=median(diffs), p95=quantile(diffs, .95), p05=quantile(diffs, .05))


def arm_summary(blocks, mode, revision):
    groups = [[t[mode][revision] for t in trials] for trials in blocks.values()]

    def aggregate(fn):
        return mean(median(fn(v) for v in rows) for rows in groups)

    totals = [v[0]/1e6 for group in groups for v in group]
    tails = [s[2] for group in groups for v in group for s in v[2:]]
    return dict(ms=aggregate(lambda v: v[0])/1e6, p50_ms=median(totals), p95_ms=quantile(totals, .95),
                first_ms=mean(g[0][0] for g in groups)/1e6,
                later_ms=mean(median(v[0] for v in g[1:]) for g in groups)/1e6,
                rss_kib=aggregate(lambda v: max(s[1] for s in v[2:])),
                starts=len(tails), missed_tail=tails.count(None),
                tail_ms=(median(v for v in tails if v is not None)/1e6
                         if tails.count(None) < len(tails) else None))


def payback(cost_ns, saved_ms):
    import math
    return math.ceil(cost_ns/(saved_ms*1e6)) if saved_ms > 0 else None


def summary(blocks, cost):
    result = {}
    for i, key in enumerate(("first", "edit")):
        arms = {k: arm_summary(blocks, k, i) for k in ARMS}
        pairs = {a+"-"+b: comparison(blocks, a, b, i) for a, b in PAIRS}
        mirror = sum(cost[k] for k in ("approve", "copy", "verify"))
        pay = dict(index=payback(cost["B"][0], pairs["R-B"]["ms"]),
                   update=payback(cost["B_update"][0], pairs["R-B"]["ms"]),
                   full=payback(mirror+cost["B"][0], pairs["A-B"]["ms"]),
                   merged=payback(mirror+cost["merge"]+cost["C"][0], pairs["A-C"]["ms"]))
        result[key] = dict(arms=arms, pairs=pairs, payback=pay)
    return result
