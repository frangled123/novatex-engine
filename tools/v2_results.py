# SPDX-License-Identifier: GPL-2.0-or-later
"""Balanced sequences and manuscript-level estimates, with no TeX dependencies."""

from statistics import mean, median

if __package__:
    from . import texmf_results as prior
else:
    import texmf_results as prior

NATIVE = ("stock", "off", "ABCD", "BCD", "ACD", "ABD", "ABC", "AB")
EXTERNAL = ("plain", "snap")
ARMS = NATIVE + EXTERNAL
PHASES = ("first", "unchanged", "edit")
# Expected behaviour of the fixed bibliography control, never an engine dispatch rule.
BIBTEX = dict(first=["lualatex", "bibtex", "lualatex", "lualatex"],
              unchanged=["lualatex", "bibtex"], edit=["lualatex", "bibtex", "lualatex"])


def schedule(project, block):
    # Williams order. One occurrence of each ordinal position and predecessor
    # per ten complete rows. Reverse the within-project order in block two.
    n = len(ARMS)
    base = [0, 1, 9, 2, 8, 3, 7, 4, 6, 5]
    if block not in (0, 1):
        raise ValueError("Expected a paired block")
    return [[ARMS[(j+project+phase*3) % n] for j in (base[::-1] if block else base)]
            for phase in range(len(PHASES))]


def values(numbers):
    return [round(f(numbers), 4) for f in (mean, median, lambda v: prior.quantile(v, .95))]


def compare(rows, other, baseline="stock"):
    """A single weight per complete manuscript, including on the reverse run."""
    by_key = {}
    for r in rows:
        if r["outcome"] == "ok" and r["arm"] in (baseline, other):
            entry = by_key.setdefault(r["key"], {}).setdefault(r["block"], {})
            if r["arm"] in entry:
                raise ValueError("Repeated arm")
            entry[r["arm"]] = r
    projects = {}
    samples = []
    for key, blocks in by_key.items():
        if not all(len(b) == 2 for b in blocks.values()):
            continue
        old = median(b[baseline]["ns"] for b in blocks.values()) / 1e6
        new = median(b[other]["ns"] for b in blocks.values()) / 1e6
        projects[key] = [old, new, old/new, 100*(old-new)/old]
        samples.extend(b[other] for b in blocks.values())
    if not projects:
        return None
    before, after, ratios, gains = [list(v) for v in zip(*projects.values())]
    interval = [round(f, 4) for f in prior.interval(gains)] if len(projects) > 1 else None
    return dict(n=len(projects), ref_ms=values(before), ms=values(after), speed=values(ratios),
                percent=round(mean(gains), 4), ci_percent=interval, slower=sum(x < 0 for x in gains),
                worst=min((round(v[3], 4), k) for k, v in projects.items()),
                peak_kib=max(r["rss"] for r in samples), retained_bytes=max(r["state"] for r in samples),
                passes=sum(r["passes"] for r in samples), pairs=len(samples),
                projects={k: [round(x, 4) for x in v] for k, v in projects.items()})
