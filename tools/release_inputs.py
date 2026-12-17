# SPDX-License-Identifier: GPL-2.0-or-later
"""Verify the reviewed recipe, untouched distribution tree and optional patches."""

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile

if __package__:
    from . import build_fmt_restore, build_lpeg_span, build_v2
    from . import build_experiment, build_profile, build_session, build_twins as native, measurements, review_sources
else:
    import build_fmt_restore, build_lpeg_span, build_v2
    import build_experiment, build_profile, build_session, build_twins as native, measurements, review_sources


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_sums(path):
    result = {}
    for line in path.read_text(encoding="ascii").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  ([\w./+-]+)", line, re.ASCII)
        require(match, f"Malformed checksum in {path.name}")
        digest, name = match.groups()
        parts = PurePosixPath(name)
        require(parts.parts and not parts.is_absolute() and ".." not in parts.parts and parts.as_posix() == name
                and name not in result, f"Unsafe or repeated checksum path {name}")
        result[name] = digest
    require(result, "Empty checksum list")
    return result


def recipe_inputs(root):
    sums = read_sums(root / "release/inputs.sha256")
    expected = {"LICENSE", "upstream.json", "requirements-pdf.txt", "tools/setup-linux.sh",
                "tools/setup_portable.py"}
    for pattern in ("engine/**/*", "patches/**/*", "tools/build_*.py", "tools/windows_*.py",
                    "tools/browser/*.js"):
        expected.update(p.relative_to(root).as_posix() for p in root.glob(pattern) if not p.is_dir())
    require(set(sums) == expected, f"Review changed input set {sorted(set(sums) ^ expected)}")
    for name, digest in sums.items():
        path = root / name
        require(not path.is_symlink() and native.sha(path) == digest, f"Changed recipe input {name}")
    sums.update(review_sources.embedded(review_sources.snapshot(root)))
    return sums


def compare_source(archive, source, notices):
    # The archive has already passed both pin checks. Compare bytes, not mtime,
    # owner or the process umask. Reject extra files in the extracted tree too.
    require(source.is_dir() and not source.is_symlink(), "Expected independent source tree")
    seen = set()
    checked_notices = set()
    with tarfile.open(archive, "r|gz") as stream:
        for entry in stream:
            if entry.isdir():
                continue
            name = entry.name.partition("/")[2]
            require(name and not name.startswith("/") and ".." not in PurePosixPath(name).parts
                    and name not in seen, "Unexpected archive layout")
            seen.add(name)
            path = source / name
            if entry.issym():
                require(path.is_symlink() and os.readlink(path) == entry.linkname,
                        f"Changed source link {name}")
                continue
            require(entry.isfile() and not path.is_symlink() and path.is_file(),
                    f"Missing or substituted source {name}")
            digest = hashlib.sha256()
            with stream.extractfile(entry) as data:
                for block in iter(lambda: data.read(1024 * 1024), b""):
                    digest.update(block)
            require(native.sha(path) == digest.hexdigest(), f"Changed upstream source {name}")
            if name in notices:
                require(notices[name] == digest.hexdigest(), f"Review upstream notice {name}")
                checked_notices.add(name)
    actual = {p.relative_to(source).as_posix() for p in source.rglob("*") if p.is_symlink() or p.is_file()}
    require(actual == seen, f"Unexpected upstream files {sorted(actual ^ seen)[:5]}")
    require(notices and notices.keys() == checked_notices, "Missing upstream notices")
    return len(seen)


def experiments(source, inputs):
    variants = {"profile": (build_profile.PATCH, build_profile.FILES),
                "fmt-restore": (build_fmt_restore.PATCH, build_fmt_restore.FILES),
                "lpeg-span": (build_lpeg_span.PATCH, build_lpeg_span.FILES),
                "v2": (build_v2.PATCH, build_v2.FILES),
                "session": (build_session.PATCH, build_session.FILES)}
    variants.update({k: (v["diff"], v["files"]) for k, v in build_experiment.EXPERIMENTS.items()})
    patches = [diff for diff, _ in variants.values()]
    require(len(set(patches)) == len(patches) == 12 and
            set(patches) == {p for p in inputs if p.startswith("patches/")}, "Unexpected patch family")
    records = {}
    for name, (diff, files) in variants.items():
        # Check each against the same pristine tree. These are alternatives.
        subprocess.run(["git", "apply", "--check", "--whitespace=error-all",
                        "--directory=" + source.relative_to(native.ROOT).as_posix(), diff],
                       cwd=native.ROOT, check=True)
        records[name] = {p: inputs[p] for p in (diff, *files)}
    return records


def clean_revision():
    root = native.ROOT
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    require(subprocess.run(["git", "diff", "--quiet", "HEAD", "--"], cwd=root).returncode == 0,
            "Review a clean Git checkout")
    extra = subprocess.check_output(["git", "ls-files", "--others", "--exclude-standard", "-z",
                                     "--", "benchmarks", "engine", "patches", "release", "tools"], cwd=root)
    require(not extra, "Untracked review inputs")
    review_sources.snapshot(root, revision)
    return revision


def audit(archive, build):
    root = native.ROOT
    revision = clean_revision()
    inputs = recipe_inputs(root)
    pin = json.loads(native.PIN.read_text())
    native.verify(archive, pin)
    notices = read_sums(root / "release/notices.sha256")
    source = build / "source"
    count = compare_source(archive, source, notices)
    optional = experiments(source, inputs)
    paths = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode().split("\0")[:-1]
    files = {name: native.sha(root / name) for name in paths}
    require(set(inputs) | {"release/inputs.sha256", "release/notices.sha256"} <= files.keys(),
            "Untracked build input")
    embedded = {p: sha for p, sha in inputs.items() if p.startswith("benchmarks/")}
    require(all(files[p] == sha for p, sha in inputs.items()), "Recipe changed during audit")
    return dict(revision=revision, sources=files, sources_sha256=measurements.digest(files),
                embedded_sources=embedded,
                upstream=pin, upstream_files=count, notice_inputs=notices, experiments=optional,
                default_patches=pin["patches"])
