#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Verify pinned kernel evidence, or explicitly export a new trial."""
import argparse
from pathlib import Path

if __package__:
    from . import kernel_trials as study
else:
    import kernel_trials as study

PINS = {
    "main": "4a235bf7c52b1498a09c6d5ac1c8998182db6f762eea62733aa40751342731fd",
    "repeat": "3ef9c96578051f00df93f71fdfb4a5fe46192d15480c2bde7b2fc3b2f42f6385",
    "empty": "08f45267614e6b419d9b12b955646a63467595d92257af10cfbc5f3aea9a0be3",
}


def main(pins, **options):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--trial", action="store_true")
    p.add_argument("--source", type=Path)
    args = p.parse_args()
    study.review(args.folder, None if args.trial else pins, args.source, **options)


if __name__ == "__main__":
    main(PINS)
