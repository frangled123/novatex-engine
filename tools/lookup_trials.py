#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Paired VM slot tests through the same kernel delivery protocol."""
if __package__:
    from . import verify_lookup as verify, kernel_results
else:
    import verify_lookup as verify
    import kernel_results

study = verify.trials
BINARY = "95481fb5ce4045ddbeeba859d0f927614c7c9728839b7701593d3581e061469f"
DIRECT = {k: v for k, v in study.DIRECT.items() if k != "pool"}
DIRECT["lookup"] = verify.LOOKUP
SETS = dict(main=("logbook", "lua-tinyyaml", "node-callback", "tide", "test-microtype"),
            repeat=("node-callback", "tide"), empty=("tide", "caption"))
PINS = {
    "empty": "22d3281ee7084fa7ab6537b448860502c49543afc52a91485af80e463161ad1d",
    "main": "4df2d4ce962081fb6f02ab60feab8cf11178fa92eea26fb102598757440995b5",
    "repeat": "6f28d61ecb097eb6f2acefc663969d19e3787cc8aa71d0d10147248244953bbe",
}


class Session(study.bench.audit.ENGINE):
    native = {k: v for k, v in verify.LOOKUP.items() if k != "NOVATEX_BOOT"}

    def __call__(self, *args):
        sample, raw, end = super().__call__(*args)
        study.need(b"NovaTeX lookup fallback" not in raw and
                   (self.audit or b"NVLOOKUP " not in raw), "Wrong Lua dispatch")
        return sample, raw, end


if __name__ == "__main__":
    import sys
    cfg = dict(binary=BINARY, direct=DIRECT, sets=SETS)
    if sys.argv[1:2] == ["review"]:
        sys.argv.pop(1)
        kernel_results.main(PINS, new="lookup", **cfg)
    else:
        study.execute(study.arguments(SETS).parse_args(), session=Session, extension=verify.module, **cfg)
