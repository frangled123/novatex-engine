# SPDX-License-Identifier: GPL-2.0-or-later
"""Physical reads before a file boundary, for a private single-writer Linux lab."""
import ctypes
import os
from pathlib import Path
import re
import struct

if __package__:
    from . import checkpoint as prior, checkpoint_guard as guard
else:
    import checkpoint as prior
    import checkpoint_guard as guard

# Expl3 syntax alone changes tokenization, not the dependency set. Actual
# executable effects still require the original path. This is defense in
# depth for inspected projects, not a proof about arbitrary TeX macros.
EFFECTS = re.compile(prior.DYNAMIC.pattern.replace(b"ExplSyntaxOn|", b"") +
                     rb"|\\(?:file_|ior_|iow_|sys_|lua_|cs:w|str_set_convert|"
                     rb"pdf_object|hook_gput|cs_generate|char_set_catcode|everyeof|"
                     rb"pdfmdfivesum|pdfcreationdate|pdfresettimer|pdfuniformdeviate)", re.I)
TEXT = (".tex", ".bbl", ".sty", ".cls", ".ltx", ".def")
MAGIC = {".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8",),
         ".pdf": (b"%PDF-",), ".ttf": (b"\0\1\0\0", b"true"), ".otf": (b"OTTO",)}


def private(name):
    p = Path(name)
    return (not p.anchor and p.as_posix() == name and
            all(not n.startswith((".", "-")) for n in p.parts) and
            not any(c in name for c in "\\:\r\n\0"))


def preflight(folder, env, entry, files):
    if env.get("FORCE_SOURCE_DATE") != "1" or not env.get("SOURCE_DATE_EPOCH"):
        return "clock"
    if not private(entry) or Path(entry).name != entry or not entry.endswith(".tex"):
        return "open-input-set"
    expected = set()
    for name, data in files.items():
        if not private(name) or len(data) > 16 << 20:
            return "input-layout"
        path = Path(name)
        expected.update(path.parents)
        if path.suffix in TEXT:
            if b"\0" in data or b"\r" in data.replace(b"\r\n", b""):
                return "input-layout"
            if EFFECTS.search(data):
                return "dynamic"
        elif path.suffix not in MAGIC or not data.startswith(MAGIC[path.suffix]):
            return "open-input-set"
    seen = set()
    for p in folder.rglob("*"):
        rel = p.relative_to(folder)
        if p.is_symlink():
            return "non-private"
        if p.is_dir() and rel in expected:
            continue
        if not p.is_file() or p.stat().st_nlink != 1:
            return "non-private"
        if rel.as_posix() in files:
            seen.add(rel.as_posix())
            continue
        if rel.parent != Path(".") or p.stem != Path(entry).stem or p.suffix not in prior.OUTPUTS:
            return "unknown-output"
        if p.suffix in (".aux", ".out", ".toc") and re.search(
                rb"\\(?:directlua|luafunction|luabytecode|latelua|openout|immediate|write[0-9])",
                p.read_bytes(), re.I):
            return "dynamic-auxiliary"
    if seen != files.keys():
        return "unstaged"
    try:
        for group in guard.scope(env):
            if isinstance(group, tuple):
                root, names = group
                for name, _ in names:
                    path = Path(root)/name
                    if path.suffix not in TEXT or EFFECTS.search(path.read_bytes()):
                        return "open-search-set"
    except (OSError, ValueError):
        return "open-search-set"
    if not (folder/(Path(entry).stem+".aux")).is_file():
        return "no-aux"
    return None


class Watch:
    """Join three observations before accepting SAVE. No missing read is
    treated as a negative lookup. The ledger keys the entire local name set."""
    def __init__(self, folder, stem, files, entry):
        self.folder, self.entry = folder, entry
        self.record = folder/(stem+".fls")
        self.names, self.events, self.opened, self.stack = {}, {}, set(), set()
        self.created, self.moves = set(), {}
        self.refused = False
        self.main_opens = 0
        lib = ctypes.CDLL(None, use_errno=True)
        self.fd = lib.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
        if self.fd < 0:
            raise OSError("Cannot observe project")
        try:
            dirs = set()
            for name in files:
                st = (folder/name).stat()
                self.names[st.st_dev, st.st_ino] = name
                dirs.update(Path(name).parents)
            for rel in dirs:
                # open, close-write, move, create, delete, self changes
                wd = lib.inotify_add_watch(self.fd, os.fsencode(folder/rel), 0xfe8)
                if wd < 0 or wd in self.events:
                    raise OSError("Incomplete input watches")
                self.events[wd] = rel
        except BaseException:
            self.close()
            raise

    def source(self, dev, ino):
        if (dev, ino) in self.names:
            self.stack.add(self.names[dev, ino])

    def drain(self):
        try:
            while True:
                data = os.read(self.fd, 65536)
                i = 0
                while i < len(data):
                    wd, mask, cookie, n = struct.unpack_from("iIII", data, i)
                    i += 16
                    name = os.fsdecode(data[i:i+n].rstrip(b"\0"))
                    i += n
                    if wd not in self.events or mask & (0x4000 | 0x8000 | 0xc08):
                        self.refused = True
                        continue
                    rel = (self.events[wd]/name).as_posix()
                    if rel in self.names.values():
                        if mask & 0x20:
                            self.opened.add(rel)
                            self.main_opens += int(rel == self.entry)
                        else:
                            self.refused = True
                    elif mask & 0x100:
                        if rel not in {self.record.stem+s for s in prior.OUTPUTS}:
                            self.created.add(rel)
                    elif mask & 0x40 and cookie and rel in self.created:
                        self.moves[cookie] = rel
                    elif mask & 0x80 and rel == self.record.name and cookie in self.moves:
                        # Web2C opens the recorder under a transient name
                        # and renames its still-open fd after learning jobname.
                        self.created.remove(self.moves.pop(cookie))
                    elif mask & 0x3c0:
                        self.refused = True
        except BlockingIOError:
            pass

    def clean(self):
        self.drain()
        try:
            data = self.record.read_text()
        except (OSError, UnicodeError):
            return False
        if self.refused or self.created or self.moves or not data.endswith("\n") or self.main_opens > 1:
            return False
        reads = {Path(os.path.abspath(self.folder/line[6:]))
                 for line in data.splitlines() if line.startswith("INPUT ")}
        return all(self.folder/name in reads for name in self.opened | self.stack | {self.entry})

    def close(self):
        os.close(self.fd)


def font_inputs(folder, names):
    # A font loader can satisfy a request from a .luc after stat() alone.
    # Neither an inotify OPEN nor a recorder entry is then guaranteed.
    return {name: guard.identity(folder/name) for name in names
            if Path(name).suffix.lower() in (".otf", ".ttf")}


class Recorded(guard.Observation):
    def __init__(self, folder, env, stem, command):
        super().__init__(folder, env, stem, command)
        self.record = guard.identity(folder/(stem+".fls"))
        self.local_fonts = font_inputs(folder, (p.relative_to(folder).as_posix()
                                                for p in folder.rglob("*") if p.is_file()))


class Project(prior.Executor):
    watch = Watch
    observe = Recorded

    def preflight(self, folder, env, entry, files):
        why = preflight(folder, env, entry, files)
        if not why and self.observed:
            # Check the finished recorder before the next pass replaces it.
            try:
                if self.observed.record != guard.identity(folder/(Path(entry).stem+".fls")):
                    return "recorder-changed"
            except (OSError, ValueError):
                return "recorder-lost"
            try:
                if self.observed.local_fonts != font_inputs(folder, files):
                    return "font-changed"
            except (OSError, ValueError):
                return "font-lost"
        return why
