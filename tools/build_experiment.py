#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build one switchable experiment from the verified archive, without other patches."""

import argparse
from pathlib import Path
import subprocess
import sys

if __package__:
    from . import build_profile, build_twins as native
else:
    import build_profile
    import build_twins as native

EXPERIMENTS = {
    "format": dict(switch="NOVATEX_FORMAT", diff="patches/0003-format.patch",
                   files=("engine/novatex-format.inc",)),
    "tokens": dict(switch="NOVATEX_TOKENS", diff="patches/0004-tokens.patch",
                   files=("engine/novatex-tokens.inc",)),
    "nodes": dict(switch="NOVATEX_NODES", diff="patches/0005-nodes.patch",
                  files=("engine/novatex-nodes.inc",)),
    "dispatch": dict(switch="NOVATEX_DISPATCH", diff="patches/0006-dispatch.patch",
                     files=("engine/novatex-dispatch.inc",)),
    "readahead": dict(switch="NOVATEX_READAHEAD", diff="patches/0007-readahead.patch",
                      files=("engine/novatex-readahead.inc",)),
    "argument": dict(switch="NOVATEX_ARGUMENT", diff="patches/0008-argument.patch",
                     files=("engine/novatex-argument.inc",)),
    "slots": dict(switch="NOVATEX_SLOTS", diff="patches/0009-slots.patch",
                  files=("engine/novatex-slots.inc",)),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("experiment", choices=EXPERIMENTS)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    try:
        target = args.output or native.ROOT / "out" / args.experiment
        build_profile.build(args.archive, args.twins.resolve(), target, args.jobs,
                            name=args.experiment, **EXPERIMENTS[args.experiment])
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Experiment build failed. {exc}")


if __name__ == "__main__":
    main()
