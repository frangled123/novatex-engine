#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Reverse-paired uninstrumented deliveries on the pinned previous and current executables."""
from pathlib import Path
import sys

if __package__:
    from . import stream_trials as prior, vthree_history as history
else:
    import stream_trials as prior
    import vthree_history as history

study = prior.study
DIRECT = {k: flags for k, flags in prior.DIRECT.items() if k != "stream"}
DIRECT.update(base30=study.bench.BULK, stream30=prior.verify.STREAM)
DIRECT.update({level: dict(study.bench.BULK, NOVATEX_V3=level) for level in history.build.LEVELS})
OPTIONS = dict(binary=history.BINARY, direct=DIRECT, policies=study.bench.POLICY,
               predecessor=(prior.BINARY, ("base30", "stream30")), account_wall=True)
PAIRS = (("bulk", "base30"), ("base30", "stream30"), ("bulk", "withdraw"),
         ("withdraw", "store"), ("store", "plan"), ("plan", "run"),
         ("withdraw", "run"), ("bulk", "run"), ("stream30", "run"),
         ("bulk", "ABauto25"), ("ABauto25", "run"))
PINS = {
    "main": "2f05da621a96d314eef2f08ac6ea80ba026c1861c25c83a4e26ea3995bdc6d11",
    "repeat": "0f70f8f8610e0ca015ab6b17ae0ed03b668db2e7fd11ce6808cb091658565544",
    "empty": "781468ee81b66dc5a341eaa64cec95f0020a542c057bec3c7919eecf6951dee1",
}


if __name__ == "__main__":
    if sys.argv[1:2] == ["review"]:
        sys.argv.pop(1)
        prior.kernel_results.main(PINS, sets=prior.SETS, new=None, comparisons=PAIRS, driver=True, **OPTIONS)
    else:
        p = study.arguments(prior.SETS)
        p.add_argument("--predecessor", type=Path, required=True)
        study.execute(p.parse_args(), sets=prior.SETS, extension=history.build,
                      prior_module=prior.verify.module, **OPTIONS)
