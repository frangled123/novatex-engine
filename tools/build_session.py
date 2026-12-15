#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build the isolated Linux session experiment independently of the timing patch."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

if __package__:
    from . import build_profile, build_twins as native
else:
    import build_profile
    import build_twins as native

PATCH = "patches/0002-session.patch"
FILES = ("engine/novatex-session.inc",)


def write_record(root, settings, record):
    launcher = native.wrapper(root, "candidate", settings)
    record["launchers"]["candidate"] = native.sha(launcher)
    # The installed editor must run its lookup probes in the exact same
    # distribution as the launcher. This local record stays under out/.
    record["inline"] = dict(protocol=1, settings=settings)
    (root / "session.json").write_text(json.dumps(record, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--output", type=Path, default=native.ROOT / "out/session")
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    if args.jobs < 1 or sys.platform != "linux":
        parser.error("Requires Linux and a positive job count")
    try:
        root, settings, record = build_profile.build_variant(
            args.archive, args.twins.resolve(), args.output, args.jobs, PATCH, FILES)
        write_record(root, settings, record)
        print("Built session engine in", root)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Session build failed. {exc}")


if __name__ == "__main__":
    main()
