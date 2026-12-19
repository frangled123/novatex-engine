# SPDX-License-Identifier: GPL-2.0-or-later
"""All previous trajectories and stock-only selection fixed before candidate exposure."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

if __package__:
    from . import arena_corpus, review_general
else:
    import arena_corpus
    import review_general

need = review_general.require
BASE = Path(__file__).resolve().parents[1]/"benchmarks"
DATA = BASE/"general"
FIRST = "fd7a8f2d54abd0fed94ec8c42a759810dc18e963eecf44fa4d6724eac56a6d05"
SELECTED = "3ce57b6f6ff177f6a7251e4434600b512d1cfa8c29b07f6b84900a9a214e7626"
SCREEN = "1e9a6df8a7480b92bd3d3e38ad8ccebbfae079cfacaa4a2551868657a755d0a1"


def read(file, signature):
    # Compare canonical LF bytes even in an autocrlf checkout. This applies
    # only to the manifest, never the actual TeX or the source digests.
    data = file.read_bytes().replace(b"\r\n", b"\n")
    need(sha256(data).hexdigest() == signature, "Changed corpus identity")
    return json.loads(data)


def registration():
    originals = read(DATA/"witness-sources.json", FIRST)
    added = read(DATA/"witness-edits.json", SELECTED)
    attempts = read(DATA/"witness-screen.json", SCREEN)
    need(len(originals) == 79 and originals.keys() == attempts["screen"].keys() and
         len(added) == 40 and added.keys() == attempts["edits"].keys() and
         len({s["digest"] for s in added.values()}) == len(added), "Changed population")
    success = {key for key, result in attempts["screen"].items() if result[0]}
    need(len(success) == 23 and success == ((set(added) & originals.keys()) | attempts["omit"].keys()) and
         not attempts["omit"].keys() & added.keys(), "Lost screening outcomes")
    for key, entry in added.items():
        if key in originals:
            need(all(entry.get(k) == v for k, v in originals[key].items()), "Changed frozen source")
        else:
            need(entry["tree"] in ("project", "original"), "Unknown origin")
        edits = attempts["edits"][key]
        need(len(edits) == len({s[2] for s in edits if s[0] and s[1]}) == 4 and
             len({s[3] for s in edits}) == 4 and len(entry["edits"]) == 3, "Incomplete prescreen")
    return originals, added, attempts


def content(roots, item):
    name = Path(item["source"])
    need(not name.is_absolute() and ".." not in name.parts, "Outside the public source set")
    data = (roots[item["tree"]]/name).read_bytes()
    if name.suffix == ".gz":
        data = gzip.decompress(data)
    need(sha256(data).hexdigest() == item["digest"], "Different source "+str(name))
    return data


def history(roots, item, prescreen):
    entry = item["entry"]
    files = {entry: content(roots, item)}
    for name, source in item.get("includes", {}).items():
        need(name not in files, "Duplicate input")
        files[name] = content(roots, source)
    steps = [("first", files)]
    for i, (name, old, new) in enumerate(item["edits"], 1):
        need(old != new and files[name].count(old.encode()) == 1, "Ambiguous edit")
        files = files | {name: files[name].replace(old.encode(), new.encode())}
        steps.append((f"revision-{i}", files))
    need([review_general.corpus.revision(files) for _, files in steps] == [r[3] for r in prescreen],
         "Revision changed since screening")
    return steps


def versions(args):
    seen, documents = set(), {}
    for project in arena_corpus.versions(args):
        name, _, entry, steps, _ = project
        seen.add(name)
        documents[sha256(steps[0][1][entry]).hexdigest()] = name
        yield project
    _, added, attempts = registration()
    need(len(documents) == len(seen) == 32 and not seen & added.keys(), "Previous group changed")
    roots = locations(args)
    for name, item in added.items():
        steps = history(roots, item, attempts["edits"][name])
        # Preserve the complete stock screen, including the duplicate.
        # A different edit script does not make a second manuscript.
        if item["digest"] in documents:
            need((name, documents[item["digest"]]) == ("boundary", "region"), "Unexpected duplicate")
            continue
        documents[item["digest"]] = name
        yield name, item["group"], item["entry"], steps, steps
    need(len(documents) == 71, "Lost distinct inputs")


def locations(args):
    return dict(project=BASE, original=DATA/"added", docs=args.docs, guides=args.guides, pictures=args.pictures)
