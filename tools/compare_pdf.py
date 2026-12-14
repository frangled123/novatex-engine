#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Reproduce a PDF-only comparison on two trusted files without rebuilding them."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

if __package__:
    from . import bench
else:
    import bench


def compare_files(reference, candidate, dpi):
    left, right = [], []
    a = bench.fingerprint(reference, dpi, evidence=left)
    b = bench.fingerprint(candidate, dpi, evidence=right)
    report = {"reference_sha256": a["pdf_sha256"], "candidate_sha256": b["pdf_sha256"]}
    for side, sample in (("reference", a), ("candidate", b)):
        if "bbox_retry" in sample:
            report[side + "_bbox_retry"] = sample["bbox_retry"]
    report["failures"] = bench.compare(a, b, left, right, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--dpi", type=int, default=120)
    args = parser.parse_args()
    if not 36 <= args.dpi <= 600:
        parser.error("36 <= dpi <= 600")
    report = bench.report_header({}, args.dpi, "pdf-pair")
    report.update(compare_files(args.reference, args.candidate, args.dpi))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(bool(report["failures"]))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError, ET.ParseError) as exc:
        print(f"PDF comparison failed: {exc}", file=sys.stderr)
        sys.exit(2)
