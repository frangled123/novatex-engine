#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Join independent audits without treating holder prefixes as new work."""
import argparse
import json
from pathlib import Path

if __package__:
    from . import verify_witness as verify, delivery_results
else:
    import verify_witness as verify
    import delivery_results

need = verify.need


def portable(value):
    # Neither transient holder IDs nor timings from the audit are performance data.
    if isinstance(value, list):
        return [portable(x) for x in value]
    if isinstance(value, dict):
        return {k: portable(v) for k, v in value.items() if k not in
                ("pid", "ns", "guard", "cpu_us", "tail", "trace", "reap_ns")}
    return value


def collate(reports):
    result = dict(build=reports[0]["build"], modes={})
    for report in reports:
        need(report["complete"] and report["build"] == result["build"] and report["build"]["audit"],
             "Partial or mixed audits")
        for name in ("effects", "controls", "damage", "fonts", "peak"):
            if name in report:
                need(name not in result, "Duplicate control group")
                result[name] = portable(report[name])
        for key, item in report["results"].items():
            mode = report["mode"]
            cases = result["modes"].setdefault(mode, {})
            need(mode in verify.MODES and key not in cases, "Duplicate audit")
            cases[key] = dict(audit=delivery_results.audit(item), rounds=[])
            for row in item["rows"]:
                if row["arm"] != "checkpoint":
                    continue
                for s in row["samples"]:
                    verify.counters(s)
                    need(("arena" in s) == ("K" in mode and ("events" in s or s.get("reason") == "no-aux")) and
                         (s["loader"] != "off") == ("Z" in mode and s["candidate"]),
                         "Unexpected module state")
                    cases[key]["rounds"].append(portable({k: s[k] for k in (
                        "events", "order", "loader", "buffers", "inflate", "arena", "rss") if k in s}))
    need(result["modes"].keys() == set(verify.MODES), "Missing module combination")
    for key in ("controls", "effects", "damage", "fonts", "peak"):
        need(result.get(key), "Missing "+key)
    for mode in verify.MODES:
        rows = result["modes"][mode]["caption"]["audit"]
        ref = result["modes"]["AB"]["caption"]["audit"]
        # Paths and trailer IDs differ between these independent runs.
        need([r[:3] for r in rows] == [r[:3] for r in ref], "Different revisions")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="+", type=Path)
    args = parser.parse_args()
    print(json.dumps(collate([json.loads((p/"proof.json").read_text()) for p in args.folders]),
                     separators=(",", ":")))
