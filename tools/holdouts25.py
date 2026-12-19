# SPDX-License-Identifier: GPL-2.0-or-later
"""Read selected source members without extracting or executing archive scripts."""
import gzip
from hashlib import sha256
import io
from pathlib import Path
import tarfile
import zipfile
import json
import subprocess

if __package__:
    from . import study25 as study
else:
    import study25 as study

need, source = study.need, study.source
PIN = "3bf4b674b9cb881b29a0cab4fa221a52ea8ce386cf9014f729b3a3767944bde5"

SUFFIXES = (".tex", ".sty", ".cls", ".bib", ".bst", ".ist", ".png", ".jpg", ".eps", ".dat", ".csv")


def digest(data):
    return sha256(data).hexdigest()


def archive(path, inner, prefix):
    files = {}

    def accept(name):
        return (name.startswith(prefix) and name.endswith((*SUFFIXES, "tbx.pdf", "gnuplot.pdf",
                                                           "pandoc_template.pdf", ".jpeg", "TFZsuperellipse_bw.pdf")))

    def add(name, data):
        member = name[len(prefix):]
        if (member in files or "\\" in member or ".." in member.split("/") or Path(member).is_absolute()
                or len(data) > 8000000):
            raise ValueError("Unexpected member")
        files[member] = data

    with zipfile.ZipFile(path) as z:
        if inner.endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(z.read(inner))) as data:
                for name in data.namelist():
                    if accept(name):
                        add(name, data.read(name))
        elif inner:
            with tarfile.open(fileobj=io.BytesIO(z.read(inner))) as t:
                for member in t:
                    if member.isfile() and accept(member.name):
                        add(member.name, t.extractfile(member).read())
        else:
            for name in z.namelist():
                if accept(name):
                    add(name, z.read(name))
    return files


def registration():
    data = source.read(source.DATA/"screen25.json", PIN)
    entries = list(data["sources"].items())
    batches = {"holdout": dict(entries[:14]), "more": dict(entries[14:23]),
               "articles": dict(entries[23:]), "edits-held": data["edits"]}
    need({k: digest((json.dumps(v, indent=1)+"\n").encode()) for k, v in batches.items()} == data["frozen"],
         "Changed preselection or edit")
    accepted = {k for k, r in data["stock"].items() if r[0]}
    need(list(batches["holdout"])[:8] == study.inputs()[0]["holdout"] and len(entries) == 31
         and data["sources"].keys() == data["stock"].keys() and
         accepted == data["edits"].keys() == data["qualified"].keys(), "Lost screen result")
    for k, rows in data["qualified"].items():
        need(len(rows) == len({r[2] for r in rows}) == len({r[3] for r in rows}) == 4 and
             rows[0] == data["stock"][k] and all(min(r[:2]) > 0 for r in rows), "Wrong edit history")
    return data


def material(args, item):
    entry = item["staged"]
    if "ctan" in item:
        path = args.ctan/item["ctan"].replace("/", "-")
        need(digest(path.read_bytes()) == item["sha256"], "Different public archive")
        files = archive(path, item["inner"], item["prefix"])
        files[entry] = files.pop(item["entry"])
    else:
        root = getattr(args, item["root"])/item["path"]
        files = {}
        for name in item["members"]:
            path = root if root.is_file() else root/(item["entry"] if name == entry else name)
            if not path.is_file():
                path = Path(str(path)+".gz")
            files[name] = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
    need({k: digest(v) for k, v in files.items()} == item["members"], "Unmatched inputs")
    return files


def versions(args):
    data = registration()
    for key, changes in data["edits"].items():
        spec = data["sources"][key]
        entry = spec["staged"]
        files = material(args, spec)
        steps = [("first", files)]
        for i, (a, b) in enumerate(changes, 1):
            need(files[entry].count(a.encode()) == 1 and a != b, "Ambiguous edit")
            files = {entry: files[entry].replace(a.encode(), b.encode())}
            steps.append((f"revision-{i}", files))
        need([study.m.prior.g.corpus.revision(f) for _, f in steps] ==
             [r[3] for r in data["qualified"][key]], "Changed revision")
        yield key, "holdout25", entry, steps, steps


def screen(args):
    data = registration()
    out = study.m.build.native.destination(args.output)
    results = {}
    with study.m.v.lab.lab(args, out) as (work, setup, trees):
        for key, item in data["sources"].items():
            live = work/"current"
            entry = item["staged"]
            files = material(args, item)
            try:
                _, row = study.m.v.measure(setup, trees, live, entry, files)
                result = [row[k] for k in ("pages", "passes", "visual", "revision")]
            except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
                result = [0, study.m.prior.delivery.old.verify.diagnosis(exc, live, entry[:-4])]
                log = live/(entry[:-4]+".log")
                if log.is_file():
                    (out/(key+".log")).write_bytes(log.read_bytes())
            finally:
                if live.exists():
                    study.m.v.lab.reset(live)
            results[key] = result
            study.save(out/"stock.json", results)
            need(result == data["stock"][key], "Different stock diagnosis "+key)


if __name__ == "__main__":
    p = study.m.v.lab.arguments()
    for key in ("guides", "pictures", "ctan"):
        p.add_argument("--"+key, type=Path, required=True)
    screen(p.parse_args())
