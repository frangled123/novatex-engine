#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Separate window validation cost from engine changes on the #102 panels."""
from pathlib import Path
import sys

if __package__:
    from . import preview_engine, kernel_trials as study, kernel_results
else:
    import preview_engine
    import kernel_trials as study
    import kernel_results

SOURCES = {
    "dependencies.py": "0b80060bf52d0550869d1509c08b93a57c8273fd4229c1f5fec6973a58ccbed4",
    "preview_engine.py": "4bde2a59080820034aff8bc39c6f8b36af4be166c7bb7134136bcf8a6229e081",
}
DIRECT = {k: v for k, v in study.DIRECT.items() if k not in ("withdraw", "pool")}
SETS = study.bench.SETS
POLICIES = study.bench.POLICY + study.POLICIES
PINS = {}


def verify(twins, directory):
    for name, digest in SOURCES.items():
        study.need(study.build.native.sha(Path(__file__).with_name(name)) == digest, "Changed input monitor")
    return preview_engine.verify(twins, directory)


if __name__ == "__main__":
    cfg = dict(direct=DIRECT, sets=SETS, binary=preview_engine.BINARY, policies=POLICIES,
               profile=sys.modules[__name__])
    if sys.argv[1:2] == ["review"]:
        sys.argv.pop(1)
        kernel_results.main(PINS, new=None, comparisons=(study.bench.POLICY,
                            *zip(study.bench.POLICY, study.POLICIES)), **cfg)
    else:
        study.execute(study.arguments(SETS).parse_args(), session=preview_engine.Candidate, **cfg)
