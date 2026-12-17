# SPDX-License-Identifier: GPL-2.0-or-later
"""Read only the reviewed originals. No discovery or execution of user projects."""

import hashlib
import json
from pathlib import Path
import subprocess

if __package__:
    from . import novatex_state
else:
    import novatex_state

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "benchmarks/general/projects.json"
PIN = "4003e83a5e60f886bd3c278bbccd907c19b22a009b40e5a13a50e651bb2c3aec"
MODES = ("retained", "plain", "snap", "preview", "strict")


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def revision(files):
    values = sorted((name, checksum(data)) for name, data in files.items())
    return checksum(json.dumps(values, separators=(",", ":")).encode())


def register():
    raw = PLAN.read_bytes().replace(b"\r\n", b"\n")
    if checksum(raw) != PIN:
        raise ValueError("Review and freeze the corpus before execution")
    return json.loads(raw)


def amend(original, anchors):
    # Offsets always refer to the unmodified byte stream, even after a longer edit.
    result = original.copy()
    limits = {k: len(v) for k, v in original.items()}
    for name, start, size, new in sorted(anchors, reverse=True):
        if not 0 <= start < start + size <= limits[name]:
            raise ValueError("Overlapping or invalid edit")
        data = result[name]
        result[name] = data[:start] + new.encode() + data[start+size:]
        limits[name] = start
    return result


def histories(project, docs, dist):
    base = {"doc": docs, "dist": dist, "repo": ROOT / "benchmarks"}[project["origin"]]
    original = {}
    for name, expected in project["inputs"].items():
        path = base / name
        if not path.is_file() or not path.resolve().is_relative_to(base.resolve()):
            raise FileNotFoundError(name)
        data = path.read_bytes()
        if checksum(data) != expected or path.name in original:
            raise ValueError(f"Unreviewed version of {name}")
        original[path.name] = data
    active = []
    result = []
    for step in project["steps"]:
        label = step["edit"]
        if label == "undo":
            active.pop()
        elif label != "first":
            active.append(project["anchors"][label])
        files = amend(original, active)
        if revision(files) != step["sha256"] or sorted(step["order"]) != sorted(MODES):
            raise ValueError("Different revision or build plan")
        result.append((step, files))
    return result


def control(key, entry, first, second, modes):
    return dict(id=key, entry=entry, group="control", steps=[
        dict(edit=label, sha256=revision(files), order=list(modes))
        for label, files in (("first", first), ("edit", second))]), [first, second]


def variants():
    header = ("\\documentclass[UTF8,fontset=fandol]{ctexart}\n"
              "\\usepackage{amsmath,unicode-math}\n\\setmathfont{XITSMath-Regular.otf}\n")
    for key in ("base", "gamma", "font", "packages", "dollar", "dollar-gamma", "entry"):
        top = header
        if key == "font":
            top = top.replace("XITSMath-Regular.otf", "XITS Math")
        if key == "packages":
            top = top.replace("amsmath,unicode-math", "amsmath}\n\\usepackage{unicode-math")
        name = "alternate.tex" if key == "entry" else "main.tex"
        text = r"\alpha+" + (r"\gamma" if key.endswith("gamma") else r"\beta")
        span = "$" + text + "$" if key.startswith("dollar") else r"\(" + text + r"\)"
        files = {name: (top + "\\begin{document}\n\\input{body.tex}\n\\end{document}\n").encode(),
                 "body.tex": b"\\input{grove.tex}\n"}
        versions = [dict(files, **{"grove.tex": f"数值 {span} 为 {n}。\n".encode()}) for n in (12, 13)]
        yield control(key, name, *versions, ["preview"])


def selector(work):
    # Exercise the old Rust gate itself. No imitation of its grammar in Python.
    rust = work / "gate.rs"
    rust.write_text('use std::{fs, path::Path};\n'
                    "type Result<T> = std::result::Result<T, &'static str>;\n"
                    f'#[path={json.dumps(str(ROOT / "engine/chapters.rs"))}] mod chapters;\n'
                    'fn main(){println!("{}",chapters::project().map(|_|"accepted").unwrap_or_else(|e|e));}')
    subprocess.run(["rustc", "--edition=2021", "-Adead_code", rust, "-o", work / "gate"],
                   check=True, timeout=40)
    return work / "gate"


def admission(gate, source, entry, files):
    hashes = {Path(k): checksum(v) for k, v in files.items()}
    old = subprocess.check_output([gate], cwd=source, timeout=5, text=True).strip()
    return dict(chapters=old, admitted=bool(novatex_state.admitted(source, Path(entry), hashes, layout={})))


def risks():
    # The only side effect is a private append-only witness. One byte per logical write.
    def write(mark):
        return (r'\directlua{local f=assert(io.open("audit.events","ab"));'
                f'assert(f:write("{mark}")); assert(f:close())' + '}\n')

    cases = [
        ("lua-read", r'\directlua{for line in io.lines("level.dat") do level=line end}',
         r'\directlua{tex.sprint(level)}', {"level.dat": b"North\n"}, {"level.dat": b"South\n"}),
        ("appears", r"\def\marking{Absent}\InputIfFileExists{optional.tex}{}{}",
         r"\marking", {}, {"optional.tex": br"\def\marking{Present}"}),
        ("shadow", r"\input{gauge.tex}", r"\marking", {}, {"gauge.tex": br"\def\marking{Upper}"}),
        ("timestamp", r"\input{value.tex}", r"\marking", {"value.tex": br"\def\marking{North}"},
         {"value.tex": br"\def\marking{South}"}),
        ("pages", "", "See page~\\pageref{last}.\\newpage\n\\input{tail.tex}\\label{last}",
         {"tail.tex": b"One."}, {"tail.tex": b"One.\\newpage Two."}),
        ("writes", write("P"), write("B") + r"\input{note.tex}", {"note.tex": b"One."}, {"note.tex": b"Two."}),
    ]
    for key, pre, body, before, after in cases:
        source = ("\\documentclass{article}\n" + pre + "\n\\begin{document}\n"
                  + body + "\n\\end{document}\n").encode()
        files = {"control.tex": source}
        yield control(key, "control.tex", files | before, files | after, MODES)
