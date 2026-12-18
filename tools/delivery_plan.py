# SPDX-License-Identifier: GPL-2.0-or-later
"""Order and acceptance criteria, independent of the TeX installation."""
NATIVE = ("stock", "off", "oldA", "oldAC", "oldC", "C", "A", "AB", "AC", "BC", "ABC")
EXTERNAL = ("plain", "snap")
UNVERIFIED = ("external-trace", "external-partial")
ARMS = NATIVE+EXTERNAL
PHASES = ("first", "edit", "second", "third")
COLD = ("stock", "off", "oldA", "oldAC", "A", "AB", "ABC")


def schedule(index, block, arms=ARMS):
    if index < 0 or block not in (0, 1) or not arms or len(set(arms)) != len(arms):
        raise ValueError("Unpaired order")
    n = len(arms)
    seq = [0] + [(i+1)//2 if i % 2 else n-i//2 for i in range(1, n)]
    if block:
        seq.reverse()
    return [[arms[(i+index+phase*3) % n] for i in seq] for phase in range(4)]


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def external_environment(env, work):
    """Keep Tenkana's control FIFOs out of the shared, verified font tree."""
    require(env["TEXMFVAR"] == env["TEXMFCACHE"] == env["XDG_CACHE_HOME"] == str(work/"cache"),
            "Unpinned font cache")
    return dict(env, XDG_CACHE_HOME=str(work/"control"))


def qualification(stock, row):
    """External commands retain only the last recorder, even after several runs."""
    same = all(stock[k] == row[k] for k in ("passes", "final_read", "write_order", "outputs"))
    if row["arm"] not in EXTERNAL:
        require(same, "Changed native trace")
        return "ok"
    if not same:
        return "external-trace"
    return "external-partial" if row["passes"] != 1 else "ok"


def native_cost(arm, first, paths, ns, guard, repeat, publish):
    # Guard time is inside execution, including on convergence passes.
    require(type(ns) is int and all(type(t) is int and 0 <= t < ns for t in (guard, repeat, publish))
            and guard + publish <= ns and repeat + publish < ns and
            (repeat == 0 if len(paths) == 1 else repeat >= len(paths)-1), "Invalid execution cost")
    for i, path in enumerate(paths):
        if path == "B":
            require("A" in arm and (not first or i > 0), "No previous body")
        if path == "I":
            require("B" in arm and first and i > 0 and paths[0] == "F" and
                    all(p == "I" for p in paths[1:i]), "No initialization holder")


def verified(rows, failed=False):
    by_arm = {r["arm"]: r for r in rows}
    require(len(rows) == len(by_arm) and "stock" in by_arm, "Missing or repeated arm")
    stock = by_arm["stock"]
    for row in rows:
        arm = row["arm"]
        require(row["ns"] > 0 and stock["revision"] == row["revision"], "Mismatched request")
        if arm in EXTERNAL and row["outcome"] not in ("ok", *UNVERIFIED):
            continue
        if failed:
            require(row["outcome"] == stock["outcome"] != "ok", "Changed reference rejection")
            continue
        require(row["outcome"] == "ok" or arm in EXTERNAL and row["outcome"] in UNVERIFIED,
                "Rejected native delivery "+arm)
        require(row["bytes"] in ("identical", "xref-id-only") and
                row["pages"] > 0 and row["rss"] > 0 and row["state"] >= 0 and
                row["visual"] and row["evidence"] and row["final_read"] and row["write_order"] and
                row["passes"] > 0 and 0 <= row["guard_ns"] <= row["ns"] and
                0 <= row["repeat_ns"] <= row["ns"] and row["published"] == row["pdf_sha256"],
                "Missing real delivery")
        require(all(row[k] == stock[k] for k in ("visual", "pages", "generated", "warnings")),
                "Changed delivery")
        require(row["outcome"] == qualification(stock, row), "Incorrect trace qualification")
        if arm not in EXTERNAL:
            require(row["evidence"] == stock["evidence"] and len(row["passes_detail"]) == row["passes"],
                    "Changed native pass evidence")
            times, paths = [], []
            for ns, reuse, reason in row["passes_detail"]:
                require(type(ns) is int and ns > 0 and reuse in ("initial", "body", "full") and
                        (not reason or reuse == "full" and reason not in ("B", "I", "F")),
                        "False execution hit")
                times.append(ns)
                paths.append(reason or reuse[0].upper())
            native_cost(arm, row["phase"] == "first", paths, row["ns"], row["guard_ns"],
                        row["repeat_ns"], row.get("publish_ns"))
            require(row["repeat_ns"] == sum(times[1:]) and
                    row["guard_ns"] <= sum(times) <= row["ns"]-row["publish_ns"], "Invalid pass budget")
