# SPDX-License-Identifier: GPL-2.0-or-later
"""A frozen extension of all 29 previous trajectories. No engine selection here."""
from hashlib import sha256
import gzip

if __package__:
    from . import frame_corpus as old
else:
    import frame_corpus as old

# Uncompressed distribution bytes. Only use renamed private copies.
GUIDES = {
    "configuration": ("base/cfgguide.tex.gz",
                      "eac7de2e441cbb0c4ad74d308d79ff935ca7cc8393838d3c8b235456eaf98965",
                      (("a command name or menu entry", "a command name or menu item"),
                       ("not very useful.", "not that useful."),
                       ("The last section considers", "The last section discusses"))),
    "numbering": ("lineno/linenoamsmathdemo.tex.gz",
                  "39fbb92bf25d5b13634f4b6b372f5d0433296329babc19f2b39ad227b0cce54f",
                  (("496, 497, 498, 499", "496, 497, 498, 500"),
                   ("Long equation with", "Long display with"),
                   ("a few refinements", "some refinements"))),
    "newsletter": ("base/ltnews35.tex.gz",
                   "0bbc9a73a233d03b9aeb732b0ba24f58c0ea01450f42b35cf174f8f343887ab1",
                   (("The issue is now fixed", "The issue is now solved"),
                    ("At the current point in time", "At the present point in time"),
                    ("is again focussing on", "is again focusing on"))),
}


def held(root):
    for name, (source, digest, changes) in GUIDES.items():
        content = gzip.decompress((root/source).read_bytes())
        if sha256(content).hexdigest() != digest:
            raise ValueError("Unexpected public manuscript "+name)
        entry = "review-"+name+".tex"
        steps = old.previous.extend(entry, [("first", {entry: content})], changes)
        yield name, "independent", entry, steps, steps


def versions(args):
    yield from old.versions(args)
    yield from held(args.guides)
