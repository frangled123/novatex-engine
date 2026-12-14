#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Apply the optional timing patch only to a third, isolated TeX Live build."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

if __package__:
    from . import build_twins as native
else:
    import build_twins as native

PATCH = "patches/0001-phase-timing.patch"
FILES = ("engine/novatex-profile.h", "engine/novatex-profile.inc")


def patch_series(patch=PATCH, files=FILES):
    return [{"path": p, "sha256": native.sha(native.ROOT / p)} for p in (patch, *files)]


def build_variant(archive, twins, target, jobs, diff, files):
    pin = json.loads(native.PIN.read_text())
    native.verify(archive, pin)
    baseline = json.loads((twins / "build.json").read_text())
    settings, configs = native.runtime(twins, create=False)
    if (baseline["upstream"] != pin or configs != baseline["texmf_cnf_sha256"] or
            baseline["format_sha256"] != native.sha(twins / "formats/lualatex.fmt")):
        raise ValueError("Rebuild the unpatched twins in this TeX environment first")
    root = native.destination(target)
    src = root / "source"
    src.mkdir()
    (root / "bin").mkdir()
    subprocess.run(["tar", "-xzf", archive.resolve(), "--strip-components=1", "--no-same-owner",
                    "-C", src], check=True)
    patch = ["git", "apply", "--whitespace=error-all", "--directory=" +
             str(src.relative_to(native.ROOT)), diff]
    subprocess.run([*patch, "--check"], cwd=native.ROOT, check=True)
    subprocess.run(patch, cwd=native.ROOT, check=True)
    for path in files:
        shutil.copyfile(native.ROOT / path, src / pin["directory"] / Path(path).name)
    env = dict(baseline["build_env"], PATH=os.environ["PATH"], HOME=settings["HOME"])
    for tool in (native.CC, native.CXX, "make"):
        binary = shutil.which(tool)
        if not binary or native.sha(Path(binary)) != baseline["toolchain"][tool]["sha256"]:
            raise ValueError(f"Different {tool} from reference build")
    optimization = baseline.get("optimization", "O0")
    if baseline["recipe"][0] != native.recipe(jobs, optimization)[0]:
        raise ValueError("Inconsistent reference optimization")
    record = {"baseline_sha256": native.sha(twins / "build.json"), "upstream": pin,
              "patches": patch_series(diff, files), "recipe": native.recipe(jobs, optimization), "launchers": {}}
    record["binary"] = native.compile_native(root, "candidate", pin, jobs, env, optimization)
    return root, settings, record


def build(archive, twins, target, jobs, *, name="profile", switch="NOVATEX_PROFILE",
          diff=PATCH, files=FILES):
    root, settings, record = build_variant(archive, twins, target, jobs, diff, files)
    for mode, value in (("off", "0"), ("on", "1"), ("default", None)):
        options = settings if value is None else {**settings, switch: value}
        path = native.wrapper(root, "candidate", options)
        path = path.rename(path.with_name(mode + "-lualatex"))
        record["launchers"][mode] = native.sha(path)
    (root / (name + ".json")).write_text(json.dumps(record, indent=2) + "\n")
    print("Built switchable", "profiling" if name == "profile" else name, "engine in", root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--twins", type=Path, default=native.ROOT / "out/twins")
    parser.add_argument("--output", type=Path, default=native.ROOT / "out/profile")
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    try:
        build(args.archive, args.twins.resolve(), args.output, args.jobs)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Profile build failed. {exc}")


if __name__ == "__main__":
    main()
