# SPDX-License-Identifier: GPL-2.0-or-later
"""A small, path-free regression input for testing paired analysis offline."""

if __package__:
    from . import v2_analysis as analysis
else:
    import v2_analysis as analysis

# Every timing retained in original order, including failures. The two
# revision hashes and phase uniquely identify a trial inside a project.
COLUMNS = ("arm", "phase", "block", "outcome", "ns", "passes", "rss", "state", "bytes",
           "pages", "decision", "events", "differences", "reason", "evidence")


def combine(parts):
    """Resume at a project boundary. Never replace a finished or partially timed project."""
    groups = []
    for i, part in enumerate(parts):
        for k in ("ordinary", "audit", "schedule", "platform", "executables", "trees"):
            if parts[0][k] != part[k]:
                raise ValueError("Changed experiment: "+k)
        for pos, g in enumerate(part["groups"]):
            if g["index"] != len(groups):
                raise ValueError("Repeated or skipped project")
            if not g["finished"]:
                if (part["finished"] or pos+1 != len(part["groups"]) or g["rows"] or
                        i+1 >= len(parts) or parts[i+1]["groups"][0]["id"] != g["id"]):
                    raise ValueError("Cannot discard a run")
                continue
            groups.append(g)
    return dict(parts[-1], groups=groups)


def freeze(data):
    checked = analysis.analyze(data)
    groups = []
    for group in data["groups"]:
        item = {k: group[k] for k in ("id", "index", "group", "references", "reference_failure",
                                      "reference_ns", "paths", "close") if k in group}
        if "reference_failure" in group:
            item["failed_revision"], = {r["revision"] for r in group["rows"]}
        records = []
        item["rows"] = []
        for r in group["rows"]:
            if r.get("evidence") is not None:
                if r["evidence"] not in records:
                    records.append(r["evidence"])
                r = dict(r, evidence=records.index(r["evidence"]))
            item["rows"].append([r.get(k) for k in COLUMNS])
        item["evidence"] = records
        groups.append(item)
    result = dict(groups=groups, columns=list(COLUMNS), audit=data["audit"], ordinary=data["ordinary"],
                  external=data["executables"], indexes=data["trees"])
    if "controls" in data:
        tests = data["controls"]
        # The raw resource inventories, timestamp diagnostics and build stay in out/.
        result["supplement"] = dict(
            cold=[dict(id=p["id"], revision=p["revision"], reference={"proof": p["reference"]["proof"]},
                       rows=[{k: v for k, v in row.items() if k not in ("stamps", "raw_inventory")}
                             for row in p["rows"]]) for p in tests["cold"]],
            bibtex=tests["bibtex"])
    if checked != analysis.analyze(expand(result)):
        raise ValueError("Lossy fixture")
    return result


def expand(saved):
    if saved["columns"] != list(COLUMNS):
        raise ValueError("Changed observation format")
    groups = []
    for project in saved["groups"]:
        item = dict(project, rows=[], finished=True)
        for fields in project["rows"]:
            if len(fields) != len(COLUMNS):
                raise ValueError("Incomplete delivery measurement")
            row = {k: value for k, value in zip(COLUMNS, fields) if value is not None}
            if "evidence" in row:
                row["evidence"] = project["evidence"][row["evidence"]]
            if "references" in project:
                row["revision"] = item["references"][int(row["phase"] in ("edit", "fresh-edit"))][0]
            else:
                row["revision"] = item["failed_revision"]
            row["key"] = item["id"]
            item["rows"].append(row)
        groups.append(item)
    result = dict(ordinary=saved["ordinary"], audit=saved["audit"], groups=groups, finished=True)
    if "supplement" in saved:
        result["controls"] = dict(saved["supplement"], build=saved["ordinary"], finished=True)
    return result
