# SPDX-License-Identifier: GPL-2.0-or-later
"""Pre-registered V2 validation set. Third party documents are local inputs only."""
from pathlib import Path

if __package__:
    from . import review_corpus as prior
else:
    import review_corpus as prior

STUDY = ("lamport", "code39", "notes", "xiaoshan", "soundings", "region")
HELD = ("story", "iroha", "sediment", "routes")
# id, group, root, entry, source ids, one real edit. Step names do not select engine paths.
EXTRA = (
    ("estuary", "study", "repo", "main.tex", {
        "v2/estuary/main.tex": "339bb7bb44794360eb6ce6b7a773f09a93b8c9aadfbd70e13ee74412feba2546",
        "v2/estuary/wind.tex": "875cca362912b2e25913d874e64ba8b76802b20c22f0110c80f98b4f2f9f3e89"},
     ("wind.tex", "West bank", "Eastern pier")),
    ("small", "holdout", "dist", "small2e.tex", {
        "tex/latex/base/small2e.tex": "6995024e85f537d32eef704a81d7f53b84aa06cb23361559d3fea3b6c5653627"},
     ("small2e.tex", "Simple Text", "Short paragraph")),
    ("annotations", "holdout", "doc", "doc-input1.tex", {
        "latex/newpax/doc-input1.tex": "8396a760e6d96ec83f734bab66989cabf3855e13bace86e39513219901fe9ea7"},
     ("doc-input1.tex", "link text", "revised caption")),
    ("bulletin", "holdout", "repo", "main.tex", {
        "v2/bulletin/main.tex": "8dc30a793ce006c8c03e1f4471131149fb7b4dccc80d1217296755e77657730c"},
     ("main.tex", "18.6", "19.1")),
    ("long", "control", "repo", "long.tex", {
        "workloads/long.tex": "ab4771a018e1177320ee7590d53da76c07beb5fe9369b3a784c59e0a292a2297"},
     ("long.tex", r"\label{end:station}", r"\label{end:station} Last reading confirmed.\par")),
)


def projects(docs, dist):
    plan = prior.register()["projects"]
    if [(p["id"], p["group"]) for p in plan] != [
            (key, group) for group, ids in (("study", STUDY), ("holdout", HELD)) for key in ids]:
        raise ValueError("Changed split")
    for p in plan:
        versions = [(s["edit"], files) for s, files in prior.histories(p, docs, dist)]
        yield p["id"], p["group"], p["entry"], versions + [("redo", versions[-2][1])]
    for key, group, base, entry, manifest, edit in EXTRA:
        original = {}
        root = {"repo": prior.ROOT/"benchmarks", "doc": docs, "dist": dist}[base].resolve()
        for name, expected in manifest.items():
            path = (root/name).resolve()
            if not path.is_relative_to(root) or prior.checksum(path.read_bytes()) != expected:
                raise ValueError("Changed input for " + key)
            original[Path(name).name] = path.read_bytes()
        filename, old, new = edit
        src = original[filename]
        if src.count(old.encode()) != 1:
            raise ValueError("Ambiguous edit")
        updated = original | {filename: src.replace(old.encode(), new.encode())}
        yield key, group, entry, [("first", original), ("edit", updated),
                                  ("undo", original), ("redo", updated)]
