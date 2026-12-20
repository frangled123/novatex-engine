#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compare fused dispatch retry removal and a separate native packet scanner."""
if __package__:
    from . import verify_arguments as verify, kernel_results
else:
    import verify_arguments as verify
    import kernel_results

study = verify.trials
BINARY = "a5d93d273af415abb64a16b35c82cadeeddf1b908ca999ea5eac84f36b927e66"
DIRECT = {k: v for k, v in study.DIRECT.items() if k != "pool"}
DIRECT.update(fused=verify.FUSED, once=verify.ONCE, packet=verify.PACKET)
SETS = dict(main=("logbook", "active", "lua-tinyyaml", "tide", "test-microtype"),
            repeat=("active", "lua-tinyyaml"), empty=("tide", "caption"))
PINS = {
    "empty": "2659261eb73e622e6b7474eea9da680715af87141f9f94d037ca341c068b4432",
    "main": "47d1e34f3b05c127b0211c63f189f8ec191b19261514418db7b29cdba2d7d00b",
    "repeat": "ec8cd06ee8eac738080c02f1f66d7745ea886b2bbd687cae3603f5c9ad9cdc08",
}


class Session(study.bench.audit.ENGINE):
    native = {k: v for k, v in verify.PACKET.items() if k != "NOVATEX_BOOT"}

    def __call__(self, *args):
        sample, raw, end = super().__call__(*args)
        study.need(b"NovaTeX arguments fallback" not in raw and
                   (self.audit or b"NVARG " not in raw), "Wrong dispatch")
        return sample, raw, end


if __name__ == "__main__":
    import sys
    cfg = dict(binary=BINARY, direct=DIRECT, sets=SETS)
    if sys.argv[1:2] == ["review"]:
        sys.argv.pop(1)
        kernel_results.main(PINS, new="packet", comparisons=(("fused", "once"),), **cfg)
    else:
        study.execute(study.arguments(SETS).parse_args(), session=Session, extension=verify.module, **cfg)
