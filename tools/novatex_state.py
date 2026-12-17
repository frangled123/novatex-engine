# SPDX-License-Identifier: GPL-2.0-or-later
"""Private working tree for a cooperating editor and explicitly stable TeX installation."""

import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time


def elapsed(t):
    return round(1000*(time.monotonic()-t), 3)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


# Only literal input names, section headings, references and text. No TeX token
# inference through arbitrary macro definitions. Require one connected rooted tree.
INPUT = re.compile(r"\\input\{([\w./ -]+\.tex)\}")
BODY = re.compile(r"(?:[\w\s.,:!?()=+~\-]|\\(?:newpage|par)\b|\\section\{[\w .-]+\}"
                  r"|\\(?:ref|pageref|label)\{[A-Za-z0-9:.-]+\})*")
MAIN = re.compile(r"\s*\\documentclass\{article\}\s*\\begin\{document\}(.*?)\\end\{document\}\s*", re.S)


def admitted(root, entry, files):
    if len(files) > 64 or any(f.suffix != ".tex" or not re.fullmatch(r"[\w./ -]+", f.as_posix())
                              for f in files):
        return None
    order = []

    def visit(name):
        path = Path(name)
        if (path not in files or path in order or path.is_absolute() or ".." in path.parts
                or path.as_posix() != name or (root / path).stat().st_size > 256*1024):
            return False
        order.append(path)
        text = (root / path).read_text(encoding="utf-8")
        if path == Path(entry.name):
            found = MAIN.fullmatch(text)
            if not found:
                return False
            text = found[1]
        # Strip only full, inert comment lines. ^^ has meaning before comment removal.
        if "^^" in text:
            return False
        text = re.sub(r"(?m)^\s*%[^\n]*$", "", text)
        # Replace inputs with a separator so two broken commands cannot form a match.
        if not BODY.fullmatch(INPUT.sub(" ", text)):
            return False
        return all(visit(child) for child in INPUT.findall(text))

    try:
        if visit(entry.name) and len(order) == len(files):
            return tuple(order)
    except (OSError, UnicodeError):
        pass
    return None


def local_files(folder):
    result = {}
    for p in folder.rglob("*"):
        if p.is_symlink() or not (p.is_file() or p.is_dir()):
            return None
        result[p.relative_to(folder)] = sha(p) if p.is_file() else None
    return result


def resources(bench, folder, entry, files):
    """Bind absolute resolved reads locally. Search probes also see earlier shadows."""
    paths, read = set(), set()
    recorder = folder / (entry.stem + ".fls")
    for line in recorder.read_text(encoding="utf-8", errors="strict").splitlines():
        if not line.startswith("INPUT "):
            continue
        p = (folder / line[6:]).absolute()
        if not p.is_file():
            return None
        if p.is_relative_to(folder):
            read.add(p.relative_to(folder))
        else:
            paths.add(p)
    if not files.keys() <= read or not any(p.suffix == ".fmt" for p in paths):
        return None
    text = (folder / (entry.stem + ".log")).read_text(encoding="utf-8").replace("\n", "")
    fonts = re.findall(r"<([^<>]+\.(?:otf|ttf|ttc|pfb))>", text)
    if not fonts:
        return None
    paths.update((folder / name).absolute() for name in fonts)
    probe = bench.executable("kpsewhich")
    names = sorted({p.name for p in paths} | {"texmf.cnf", "texmfcnf.lua", "article.cls",
                                               "fonttext.cfg", "language.dat", "luaotfload.conf"})
    if any(n.startswith("-") for n in names) or len(names) > 256:
        return None
    p = subprocess.run([probe, "-progname=lualatex", "-all", *names], cwd=folder, env=bench.ENV,
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    # Some TeX Live builds return the number of unresolved optional probes.
    if not 0 <= p.returncode < len(names) or p.stderr or b"article.cls" not in p.stdout:
        return None
    for item in p.stdout.decode().splitlines():
        paths.add((folder / item).absolute())
    return (sha(Path(probe)), p.stdout, tuple((p, p.resolve(), sha(p)) for p in sorted(paths)))


class Session:
    def __init__(self, side):
        self.side = side
        self.space = self.saved = None
        self.program = Path(sys.argv[0]).resolve()
        self.program_sha = sha(self.program)
        self.debt = self.cooldown = 0

    def check_version(self):
        if sha(self.program) != self.program_sha:
            raise RuntimeError("CLI changed, restart the session")

    def drop(self):
        self.saved = None
        if self.space:
            self.space.cleanup()
            self.space = None

    def evidence(self, bench, folder, entry, files):
        try:
            return resources(bench, folder, entry, files)
        except (RuntimeError, OSError, UnicodeError, subprocess.SubprocessError):
            return None

    def select(self, bench, root, entry, files, target, runtime, note):
        t = time.monotonic()
        order = admitted(root, entry, files)
        reason = "cold"
        old = self.saved
        note["setup_ms"] = 0
        note["discard_ms"] = 0
        if self.cooldown:
            self.cooldown -= 1
            reason = "setup-cooldown"
            order = None
        elif not order:
            reason = "unsupported-project"
        elif old:
            folder = old["folder"]
            if runtime != old["runtime"] or bench.ENV != old["env"]:
                reason = "tools-changed"
            elif order != old["order"]:
                reason = "input-order-changed"
            elif local_files(folder) != old["private"]:
                reason = "private-state-changed"
            elif target.is_symlink() or not target.is_file() or sha(target) != old["result"]["sha256"]:
                reason = "draft-changed"
            elif (self.evidence(bench, folder, entry, old["files"]) != old["resources"]
                  or bench.measurements.tex_inputs(folder, jobname=entry.stem,
                                                   all_recorded=True) != old["manifest"]):
                reason = "lookup-or-resource-changed"
            else:
                note["guard_ms"] = elapsed(t)
                note["decision"] = "result" if files == old["files"] else "retained"
                return folder, order, old
        note.update(decision="cold", reason=reason, guard_ms=elapsed(t))
        d = time.monotonic()
        self.drop()
        if old and self.debt > old["cold_ms"] / 2:
            self.cooldown = 2
            self.debt = 0
        self.debt = 0
        self.space = tempfile.TemporaryDirectory(prefix="edit-", dir=self.side)
        note["discard_ms"] = elapsed(d)
        return Path(self.space.name) / "preview", order, None

    def remember(self, bench, folder, entry, files, runtime, order, row, result, old):
        if not order:
            self.drop()
            return
        t = time.monotonic()
        key = self.evidence(bench, folder, entry, files)
        private = local_files(folder)
        cost = elapsed(t)
        result["setup_ms"] = cost
        if (not key or not private or bench.measurements.tex_inputs(
                folder, jobname=entry.stem, all_recorded=True) != row["manifest"]
                or any(private.get(f) != h for f, h in files.items())
                or any(private.get(Path(name)) != h for name, h in row["aux"].items())
                or set(row["generated"]) != {entry.stem + ".aux"}
                or row["generated"] != row["aux"]):
            result["retired"] = "incomplete-evidence"
            self.drop()
            return
        full = sum(row["passes_ms"]) + row["inspect_ms"]
        self.debt += cost + result["guard_ms"]
        if old:
            self.debt = max(0, self.debt + full - old["cold_ms"])
        budget = old["cold_ms"] if old else full
        result["estimated_debt_ms"] = round(self.debt, 3)
        if self.debt >= budget:
            result["retired"] = "cost"
            self.drop()
            self.debt, self.cooldown = 0, 3
            return
        self.saved = dict(folder=folder, files=files, runtime=runtime, order=order, private=private,
                          env=bench.ENV.copy(), resources=key, manifest=row["manifest"], result=result, aux=row["aux"], cold_ms=budget)
