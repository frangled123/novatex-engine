#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Same revisions and old policies, with both a withdrawal arm and the prior binary."""
import sys

if __package__:
    from . import kernel_results, verify_stream as verify
else:
    import kernel_results
    import verify_stream as verify

study = verify.study
BINARY = "a741859215a97d256a46b6001fe99068636e909a887647015d3eb09f45e900aa"
DIRECT = {k: v for k, v in study.DIRECT.items() if k != "pool"}
DIRECT["stream"] = verify.STREAM
SETS = {k: study.bench.SETS[k] for k in ("main", "repeat", "empty")}
OPTIONS = dict(binary=BINARY, direct=DIRECT, policies=study.bench.POLICY, account_wall=True)
PAIRS = (("bulk", "withdraw"), ("withdraw", "stream"), ("bulk", "stream"),
         ("bulk", "ABauto25"), ("ABauto25", "stream"))
PINS = {
    "main": "76a1c3c301e9cf573eeb08067821bcb5ce836fc2665729a48eae1c96d6568204",
    "repeat": "8fa77d749a0b96e8d633019a874cf93a4ffb9d0d7d6e5486df8c3e6f169ec941",
    "empty": "14715e07c859716f80ad0a379d38cd6c3a7079bccef2fe9fdb4195a83168bea6",
}


if __name__ == "__main__":
    if sys.argv[1:2] == ["review"]:
        sys.argv.pop(1)
        kernel_results.main(PINS, sets=SETS, new=None, comparisons=PAIRS, **OPTIONS)
    else:
        study.execute(study.arguments(SETS).parse_args(), sets=SETS, extension=verify.module, **OPTIONS)
