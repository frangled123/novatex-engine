# SPDX-License-Identifier: GPL-2.0-or-later
"""Two previously unused manuals, pinned before the frame implementation."""
import gzip
from hashlib import sha256

if __package__:
    from . import delivery_corpus as previous
else:
    import delivery_corpus as previous


HELD = {
    "bxguide": ("docs", "latex/bxcjkjatype/bxcjkjatype.tex.gz",
                "24b226ad0cf4eb075c3a496088c27afce138498a8eee397a49f0ef9c2eda1fc4",
                (("The available options", "The supported options"),
                 ("a workaround for this problem", "a solution to this issue"),
                 ("You can use only TrueType fonts", "Only TrueType fonts can be used"))),
    "amsguide": ("manuals", "amsldoc.tex",
                 "c842a86ff194288d430697d7f501fcfece2da263ff9b66c8d32c752a8724e142",
                 (("This documentation describes", "This manual describes"),
                  ("This error is often", "This error is frequently"),
                  ("The front matter, including", "The opening pages, including"))),
}


def versions(args):
    yield from previous.versions(args)
    for key, (tree, name, digest, edits) in HELD.items():
        src = (getattr(args, tree)/name).read_bytes()
        if name.endswith(".gz"):
            src = gzip.decompress(src)
        if sha256(src).hexdigest() != digest:
            raise ValueError("Unexpected manual "+key)
        entry = "review-"+key+".tex"
        steps = previous.extend(entry, [("first", {entry: src})], edits)
        yield key, "manual", entry, steps, steps
