#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Create a deterministic Python source archive, or install it in a new private prefix."""

import argparse
import hashlib
import io
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = "novatex-dev.pyz"


def archive():
    files = {"__main__.py": "tools/novatex_cli.py", "LICENSE": "LICENSE",
             "requirements-pdf.txt": "requirements-pdf.txt", "NOTICE": "release/preview-notice.txt"}
    for name in ("bench.py", "measurements.py", "pdf_semantics.py", "novatex_state.py", "novatex_prefix.py"):
        files[name] = "tools/" + name
    data = {key: (ROOT / name).read_bytes() for key, name in files.items()}
    manifest = {key: hashlib.sha256(value).hexdigest() for key, value in data.items()}
    data["MANIFEST.json"] = (json.dumps(manifest, sort_keys=True) + "\n").encode()
    output = io.BytesIO()
    output.write(b"#!/usr/bin/env python3\n")
    with zipfile.ZipFile(output, mode="w", compression=zipfile.ZIP_STORED) as bundle:
        for name in sorted(data):
            entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            bundle.writestr(entry, data[name])
    return output.getvalue()


def manage(action, location):
    payload = archive()
    if action == "build":
        target = location
    else:
        target = location / PROGRAM
        if action == "uninstall":
            if (location.is_symlink() or target.is_symlink() or not target.is_file()
                    or target.read_bytes() != payload or set(location.iterdir()) != {target}):
                raise ValueError("Changed installation. Keep the files and inspect this prefix.")
            target.unlink()
            location.rmdir()
            return
        location.mkdir(mode=0o700)
    with target.open("xb") as stream:
        stream.write(payload)
    target.chmod(0o700)
    print(hashlib.sha256(payload).hexdigest(), target)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("build", "install", "uninstall"))
    cli.add_argument("location", type=Path, help="new .pyz file or dedicated installation directory")
    opt = cli.parse_args()
    try:
        manage(opt.action, opt.location)
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
