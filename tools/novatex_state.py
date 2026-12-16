# SPDX-License-Identifier: GPL-2.0-or-later
"""Private working tree for a cooperating editor and explicitly stable TeX installation."""

from concurrent.futures import ThreadPoolExecutor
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


# Literal inputs, section headings, references and text. The second profile
# adds closed math spans with explicit commands. No user macro definitions.
INPUT = re.compile(r"\\input\{([\w./ -]+\.tex)\}")
BODY = re.compile(r"(?:[\w\s.,:!?()=+~\-，。！？、：；（）]|\\(?:newpage|par)\b|\\section\{[\w .-]+\}"
                  r"|\\(?:ref|pageref|label)\{[A-Za-z0-9:.-]+\})*")
LENGTH = r"\\setlength\{\\(?:parindent|parskip)\}\{[0-9]{1,2}(?:\.[0-9]{1,2})?(?:pt|em|ex|mm)\}"
MAIN = re.compile(r"\s*\\documentclass(?:\{article\}|"
                  r"(?P<cjk>\[UTF8,fontset=fandol\]\{ctexart\}\s*"
                  r"\\usepackage\{amsmath,unicode-math\}\s*\\setmathfont\{XITSMath-Regular\.otf\}))"
                  r"\s*(?P<layout>(?:" + LENGTH + r"\s*){0,2})"
                  r"\\begin\{document\}(?P<body>.*?)\\end\{document\}\s*", re.S)
SYMBOLS = (r"(?:[A-Za-z0-9\s_.,+=(){}^/\-]|\\,|"
           r"\\(?:frac|sqrt|mathrm|sum|times|cdot|le|ge|Delta|alpha|beta|pi)(?![A-Za-z]))+")
MATH = re.compile(r"\\\(" + SYMBOLS + r"\\\)|\\\[" + SYMBOLS + r"\\\]")


def admitted(root, entry, files, *, layout=None):
    if len(files) > 64 or any(f.suffix != ".tex" or not re.fullmatch(r"[\w./ -]+", f.as_posix())
                              for f in files):
        return None
    order = []
    cjk = False

    def visit(name):
        nonlocal cjk
        path = Path(name)
        if (path not in files or path in order or path.is_absolute() or ".." in path.parts
                or path.as_posix() != name or (root / path).stat().st_size > 256*1024):
            return False
        order.append(path)
        data = (root / path).read_bytes()
        if layout is not None and hashlib.sha256(data).hexdigest() != files[path]:
            raise RuntimeError("Source changed during layout admission")
        text = data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        # ^^ processing precedes comment removal, including in the preamble.
        if "^^" in text:
            return False
        text = re.sub(r"(?m)^[ \t]*%[^\n]*$", "", text)
        if path == Path(entry.name):
            found = MAIN.fullmatch(text)
            if not found:
                return False
            if layout is None and found["layout"]:
                return False
            if layout is not None:
                neutral = text[:found.start("layout")] + text[found.end("layout"):]
                layout.update(style=found["layout"], neutral=hashlib.sha256(neutral.encode()).digest())
            cjk = found["cjk"] is not None
            text = found["body"]
        children = INPUT.findall(text)
        if cjk:
            text = MATH.sub(" ", text)
        # Replace inputs with a separator so two broken commands cannot form a match.
        if INPUT.findall(text) != children or not BODY.fullmatch(INPUT.sub(" ", text)):
            return False
        return all(visit(child) for child in children)

    try:
        if visit(entry.name) and len(order) == len(files):
            return tuple((cjk, path) for path in order)
    except (OSError, UnicodeError):
        pass
    return None


# This deliberately recognises a small subset of actual LaTeX output.
# Neither an extension nor a matching checksum makes arbitrary TeX safe.
SECTION = re.compile(r"\\@writefile\{toc\}\{\\contentsline \{section\}\{\\numberline \{[0-9]+\}"
                     r"[\w .-]+\}\{[0-9]+\}\{\}\\protected@file@percent \}")
LABEL = re.compile(r"\\newlabel\{[A-Za-z0-9:.-]+\}\{\{[0-9]+\}\{[0-9]+\}\{\}\{section\.[0-9]+\}\{\}\}")


def layout_seed(folder, entry, hashes):
    """Read exactly the sole auxiliary produced by our last checked full pass."""
    name = entry.stem + ".aux"
    try:
        path = folder / name
        if path.is_symlink() or path.stat().st_size > 1024*1024:
            return None
        data = path.read_bytes()
        if hashes != {name: hashlib.sha256(data).hexdigest()}:
            return None
        lines = data.decode("utf-8").replace("\r\n", "\n").split("\n")
    except (OSError, UnicodeError):
        return None
    if (len(lines) < 3 or lines[0] != "\\relax " or lines[-1]
            or not re.fullmatch(r"\\gdef \\@abspage@last\{[0-9]+\}", lines[-2])
            or any(not (SECTION.fullmatch(s) or LABEL.fullmatch(s)) for s in lines[1:-2])):
        return None
    return data


def local_files(folder, *, skip=None):
    result = {}
    for p in folder.rglob("*"):
        if p.is_symlink() or not (p.is_file() or p.is_dir()):
            return None
        if p != skip:
            result[p.relative_to(folder)] = sha(p) if p.is_file() else None
    return result


class Unobserved(Exception):
    """A public reason code, never a file name, tool output or environment value."""


def lookup_paths(folder, completed, count):
    """Decode kpsewhich -all without losing negative probes or splitting spaces."""
    status = completed.returncode
    if not 0 <= status < count:
        raise Unobserved("lookup-exit")
    if completed.stderr:
        reason = "warning" if b"warning" in completed.stderr.lower() else "diagnostic"
        raise Unobserved("lookup-stderr-" + reason)
    lines = completed.stdout.split(b"\n")
    if lines.pop() or b"\0" in completed.stdout:
        raise Unobserved("lookup-invalid-output")
    items = [line.removesuffix(b"\r").decode("utf-8") for line in lines]
    # Kpathsea 6.4.2 prints one blank for each miss except a possible final
    # miss. Older builds emit no blanks. Never interpret a blank as cwd.
    blanks = items.count("")
    if blanks and status not in (blanks, blanks + 1):
        raise Unobserved("lookup-miss-count")
    matches = []
    for item in items:
        if item == "":
            continue
        resolved = (folder / item).absolute()
        if "\r" in item or not resolved.is_file():
            raise Unobserved("lookup-path-unresolved")
        matches.append(resolved)
    if not any(p.name.casefold() == "article.cls" for p in matches):
        raise Unobserved("lookup-no-class")
    if len(matches) < count - status:
        raise Unobserved("lookup-too-few-results")
    return matches


def search(probe, env, folder, names, parallel):
    """Keep the full ordered evidence of every invocation, including negative slots."""
    def query(group):
        return subprocess.run([probe, "-progname=lualatex", "-all", *group], cwd=folder, env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=10)

    if not parallel:
        p = query(names)
        return lookup_paths(folder, p, len(names)), (tuple(names), p.returncode, p.stdout)

    # Contiguous slices keep query order independent of worker completion.
    # End each with the same required class so even an otherwise all-miss
    # range has a positive control and no ambiguous terminal miss.
    rest = [name for name in names if name != "article.cls"]
    n = len(rest)
    groups = [(*rest[i*n//3:(i+1)*n//3], "article.cls") for i in range(3)]
    paths, evidence, classes = [], [], None
    with ThreadPoolExecutor(max_workers=3) as pool:
        for group, p in zip(groups, pool.map(query, groups)):
            found = lookup_paths(folder, p, len(group))
            current = tuple(path for path in found if path.name.casefold() == "article.cls")
            if classes is not None and classes != current:
                raise Unobserved("lookup-inconsistent-class")
            classes = current
            evidence.append((group, p.returncode, p.stdout))
            paths.extend(found)
    return paths, tuple(evidence)


def resources(bench, folder, entry, files, *, parallel=False):
    """Bind absolute resolved reads locally. Search probes also see earlier shadows."""
    paths, read = {}, set()
    private = folder.resolve(strict=True)
    recorder = folder / (entry.stem + ".fls")
    for line in recorder.read_text(encoding="utf-8", errors="strict").splitlines():
        if not line.startswith("INPUT "):
            continue
        p = (folder / line[6:]).absolute()
        if not p.is_file():
            kind = "directory" if p.is_dir() else "special" if p.exists() else "missing"
            scope = "relative" if not Path(line[6:]).is_absolute() else "absolute"
            ext = p.suffix.lower()
            if ext not in (".tex", ".aux", ".cfg", ".fmt", ".lua", ".luc", ".cnf",
                           ".log", ".otf", ".ttf", ".cls", ".sty", ".def", ".map"):
                ext = "-other"
            raise Unobserved(f"recorder-{scope}-{kind}{ext}")
        actual = p.resolve(strict=True)
        if actual.is_relative_to(private):
            read.add(actual.relative_to(private))
        else:
            paths[str(p)] = p
    if not files.keys() <= read:
        raise Unobserved("entry-not-recorded" if Path(entry.name) not in read else "input-not-recorded")
    if not any(p.suffix.casefold() == ".fmt" for p in paths.values()):
        raise Unobserved("format-not-recorded")
    text = (folder / (entry.stem + ".log")).read_text(encoding="utf-8").replace("\n", "")
    fonts = re.findall(r"<([^<>]+\.(?:otf|ttf|ttc|pfb))>", text)
    if not fonts:
        raise Unobserved("font-not-recorded")
    if any(not (folder / name).is_file() for name in fonts):
        raise Unobserved("font-path-unresolved")
    for name in fonts:
        p = (folder / name).absolute()
        paths[str(p)] = p
    probe = bench.executable("kpsewhich")
    names = sorted({p.name for p in paths.values()} | {"texmf.cnf", "texmfcnf.lua", "article.cls",
                                                        "fonttext.cfg", "language.dat", "luaotfload.conf"})
    if any(n.startswith("-") for n in names) or len(names) > 256:
        raise Unobserved("probe-name-or-budget")
    matches, results = search(probe, bench.ENV, folder, names, parallel)
    for path in matches:
        paths[str(path)] = path
    # Keep raw bytes (including negative slots, aliases and search order) and
    # the exact requests in process memory. Never serialize the local paths.
    tool = (probe, str(Path(probe).resolve(strict=True)), sha(Path(probe)))
    return (tool, results, tuple((name, str(path.resolve(strict=True)), sha(path))
                                 for name, path in sorted(paths.items())))


class Session:
    def __init__(self, side, engine=None, parallel_lookups=False, layout_aux=False):
        self.side = side
        self.parallel_lookups = parallel_lookups
        self.layout_aux = layout_aux
        self.layout = {}
        self.space = self.saved = None
        self.installation = self.worker = self.prefix = self.fallback = None
        self.backend = None
        if engine:
            if __package__:
                from . import novatex_prefix
            else:
                import novatex_prefix
            self.installation, self.fallback = novatex_prefix.open_engine(engine)
            self.backend = novatex_prefix
        self.issue = None
        self.program = Path(sys.argv[0]).resolve()
        self.program_sha = sha(self.program)
        self.debt = self.cooldown = 0

    def check_version(self):
        if sha(self.program) != self.program_sha:
            raise RuntimeError("CLI changed, restart the session")

    def drop(self):
        self.saved = None
        if self.worker:
            self.worker.close()
            self.worker = None
        if self.space:
            self.space.cleanup()
            self.space = None

    def evidence(self, bench, folder, entry, files):
        self.issue = None
        try:
            return resources(bench, folder, entry, files,
                             parallel=self.parallel_lookups and self.prefix is not None)
        except Unobserved as exc:
            self.issue = str(exc)
        except (RuntimeError, OSError, UnicodeError, subprocess.SubprocessError) as exc:
            self.issue = "observation-" + type(exc).__name__
        return None

    def prepare(self, bench, folder, entry, files):
        """Sample the post-pass search while the main thread reads the PDF."""
        start = time.monotonic()
        before = local_files(folder, skip=folder / (entry.stem + ".pdf"))
        key = self.evidence(bench, folder, entry, files)
        return before, key, elapsed(start)

    @staticmethod
    def validate(folder, pdf, observation):
        before, _, _ = observation
        now = local_files(folder, skip=pdf)
        if not before or before != now:
            raise RuntimeError("Private state changed during PDF checks")

    def select(self, bench, root, entry, files, target, runtime, note):
        t = time.monotonic()
        self.layout = {}
        order = admitted(root, entry, files, layout=self.layout if self.layout_aux else None)
        reason = "cold"
        old = self.saved
        style = self.layout.get("style")
        previous = old.get("layout", {}) if old else {}
        ordinary = bool(style or previous.get("style"))
        if self.layout_aux:
            note["layout_aux"] = "unsupported" if not order else "cold" if ordinary else "inactive"
        note["setup_ms"] = 0
        note["discard_ms"] = 0
        if self.parallel_lookups:
            note["lookup_groups"] = 0
        if self.fallback:
            note["engine_session"] = dict(decision="fallback", reason=self.fallback)
        if self.installation:
            self.prefix = None
            engine = note["engine_session"] = dict(decision="fallback", reason="unsupported-profile")
            if order and order[0][0]:
                self.prefix = self.backend.boundary((root / entry.name).read_bytes())
                engine["reason"] = "no-line-boundary"
                if any(bench.ENV.get(k) for k in ("TEXINPUTS", "LUAINPUTS", "LUATEXINPUTS", "TEXMFOUTPUT")):
                    order = self.prefix = None
                    engine["reason"] = "custom-search"
        if style and order and any(bench.ENV.get(k) for k in ("TEXINPUTS", "LUAINPUTS", "LUATEXINPUTS", "TEXMFOUTPUT")):
            order = None
            note["layout_aux"] = "custom-search"
        if style and self.installation and order:
            engine["reason"] = "layout-only"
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
            elif ordinary and style != previous.get("style") and (
                    self.layout["neutral"] != previous.get("neutral") or
                    any(files[k] != old["files"][k] for k in files if k != Path(entry.name))):
                reason = "mixed-layout-edit"
            elif style == previous.get("style") and self.prefix != old.get("prefix"):
                reason = "prefix-changed"
            elif self.worker and self.worker.process and self.worker.process.poll() is not None:
                reason = "engine-exit"
            elif local_files(folder) != old["private"]:
                reason = "private-state-changed"
            elif target.is_symlink() or not target.is_file() or sha(target) != old["result"]["sha256"]:
                reason = "draft-changed"
            elif ordinary and (seed := layout_seed(folder, entry, old["aux"])) is None:
                reason = "unsafe-aux"
            elif (self.evidence(bench, folder, entry, old["files"]) != old["resources"]
                  or bench.measurements.tex_inputs(folder, jobname=entry.stem,
                                                   all_recorded=True) != old["manifest"]):
                reason = "lookup-or-resource-changed"
                if self.issue:
                    note["evidence_issue"] = self.issue
            else:
                if self.parallel_lookups:
                    note["lookup_groups"] = 3 if self.prefix else 1
                note["guard_ms"] = elapsed(t)
                if ordinary:
                    # No inherited directory, engine, open file or cached PDF.
                    # Carry the checked bytes across this single call only.
                    discard = time.monotonic()
                    self.drop()
                    self.space = tempfile.TemporaryDirectory(prefix="edit-", dir=self.side)
                    note.update(decision="retained", layout_aux="seeded", discard_ms=elapsed(discard))
                    if self.installation:
                        note["engine_session"] = dict(decision="fallback", reason="layout-only")
                    return Path(self.space.name) / "preview", order, dict(old, seed=seed)
                note["decision"] = "result" if files == old["files"] else "retained"
                if self.prefix:
                    if note["decision"] == "result":
                        note["engine_session"] = dict(decision="result")
                    else:
                        note["engine_session"] = {}
                        if not self.worker or not self.worker.process:
                            self.worker = self.backend.Worker(folder, entry, self.prefix)
                return folder, order, old
        note.update(decision="cold", reason=reason, guard_ms=elapsed(t))
        if self.prefix and not style:
            note["engine_session"] = dict(decision="seed" if order else "fallback", reason=reason)
        d = time.monotonic()
        self.drop()
        if old and self.debt > old["cold_ms"] / 2:
            self.cooldown = 2
        self.debt = 0
        self.space = tempfile.TemporaryDirectory(prefix="edit-", dir=self.side)
        note["discard_ms"] = elapsed(d)
        folder = Path(self.space.name) / "preview"
        if self.prefix and order and not style:
            # Use the mandatory second pass to initialise. Nothing survives
            # the request unless the aux stabilises and remember() succeeds.
            self.worker = self.backend.Worker(folder, entry, self.prefix)
        return folder, order, None

    def remember(self, bench, folder, entry, files, runtime, order, row, result, old):
        # Do fallible reads before publication. Keep the private tree alive until
        # the caller moves the checked PDF or discards this entire attempt.
        self.saved = None
        if not order:
            return
        if self.parallel_lookups:
            result["lookup_groups"] = 3 if self.prefix else 1
        t = time.monotonic()
        if "observation" in row:
            before, key, result["observer_ms"] = row["observation"]
        else:
            key = self.evidence(bench, folder, entry, files)
        private = local_files(folder, skip=folder / (entry.stem + ".pdf"))
        if (not private or ("observation" in row and before != private)
                or any(private.get(f) != h for f, h in files.items())
                or any(private.get(Path(name)) != h for name, h in row["aux"].items())):
            raise RuntimeError("Private inputs changed before publication")
        manifest = row["manifest"]
        fonts = {manifest["files"][i]["name"].casefold() for i in manifest["log_fonts"]}
        issue = None
        if not key:
            issue = self.issue or "no-evidence"
        elif old and key != old["resources"]:
            issue = "post-pass-lookup-changed"
        elif order[0][0] and not any(name.startswith("fandol") for name in fonts):
            issue = "cjk-font-not-recorded"
        elif order[0][0] and "xitsmath-regular.otf" not in fonts:
            issue = "math-font-not-recorded"
        elif bench.measurements.tex_inputs(folder, jobname=entry.stem, all_recorded=True) != manifest:
            raise RuntimeError("Recorded inputs changed before publication")
        elif set(row["generated"]) != {entry.stem + ".aux"} or row["generated"] != row["aux"]:
            issue = "unexpected-generated-files"
        elif (self.layout.get("style") or (old and "seed" in old)) and layout_seed(folder, entry, row["aux"]) is None:
            issue = "unsafe-aux"
        cost = elapsed(t)
        result["setup_ms"] = cost
        if issue:
            result["retired"] = "incomplete-evidence"
            result["evidence_issue"] = issue
            return
        full = sum(row["passes_ms"]) + row["inspect_ms"]
        self.debt += cost + result["guard_ms"]
        if old:
            self.debt = max(0, self.debt + full - old["cold_ms"])
        budget = old["cold_ms"] if old else full
        result["estimated_debt_ms"] = round(self.debt, 3)
        if self.debt >= budget:
            result["retired"] = "cost"
            self.debt, self.cooldown = 0, 3
            return
        self.saved = dict(folder=folder, files=files, runtime=runtime, order=order, layout=self.layout,
                          private=private, prefix=self.prefix,
                          env=bench.ENV.copy(), resources=key, manifest=row["manifest"], result=result, aux=row["aux"], cold_ms=budget)
