#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Make the original canopy report and its raster transect in a new directory."""

import argparse
from pathlib import Path
import struct
import zlib


ROOT = Path(__file__).resolve().parents[1] / "benchmarks/canopy"


def strip(drift):
    """A synthetic grayscale transect with four wet patches."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    w, h = 128, 24
    cells = [(15, 8), (48, 14), (76 + drift, 11), (113, 16)]
    pixels = bytearray()
    for y in range(h):
        pixels.append(0)
        for x in range(w):
            r = min((x-a)**2 + (y-b)**2 for a, b in cells)
            pixels.append(35 + min(190, 2*r))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))


def revisions():
    files = {p.name: p.read_bytes() for p in sorted(ROOT.glob("*.tex"))}
    files["strip.png"] = strip(0)
    yield "first", files
    for label, name, old, new in [
        ("preamble", "main.tex", "linkcolor=blue", "linkcolor=teal"),
        ("early", "field.tex", "石桥", "青石桥"),
        ("middle", "balance.tex", "一小杯水", "两小杯水"),
        ("late", "rounds.tex", "抄录错误", "读数抄录错误"),
        ("external", "strip.png", strip(0), strip(7)),
    ]:
        if isinstance(old, str):
            old, new = old.encode(), new.encode()
        if files[name].count(old) != 1:
            raise ValueError("Ambiguous canopy edit " + label)
        files = {**files, name: files[name].replace(old, new)}
        yield label, files


def stage(folder):
    folder.mkdir(parents=True)
    for name, content in next(revisions())[1].items():
        (folder / name).write_bytes(content)
    return folder / "main.tex"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    print(stage(parser.parse_args().output))
