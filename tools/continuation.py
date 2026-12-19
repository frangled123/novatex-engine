# SPDX-License-Identifier: GPL-2.0-or-later
"""Physical reads before a file boundary, for a private single-writer Linux lab."""
import ctypes
import os
from pathlib import Path
import re
import struct
from typing import NamedTuple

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


def preflight(folder, env, entry, files, *, effects=EFFECTS.search, reject_package=None):
    if reject_package and any(reject_package(Path(n), data) for n, data in files.items()):
        return "local-package"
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
            if effects(data):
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
                    if path.suffix not in TEXT:
                        return "open-search-set"
                    data = path.read_bytes()
                    if reject_package and reject_package(path, data):
                        return "local-package"
                    if effects(data):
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

    def initial(self):
        # Before the first source token there must be no other local input.
        if self.opened != self.stack or self.stack != {self.entry} or self.main_opens != 1:
            return False
        for record in self.record.read_text().splitlines():
            if record.startswith("INPUT "):
                p = Path(os.path.abspath(self.folder/record[6:]))
                if p.is_relative_to(self.folder) and p != self.folder/self.entry:
                    return False
        return True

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
    effects = staticmethod(EFFECTS.search)
    reject_package = None

    def preflight(self, folder, env, entry, files):
        why = preflight(folder, env, entry, files, effects=self.effects, reject_package=self.reject_package)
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


def cache_stamp(env):
    """Private lab. Verify the whole writable font cache namespace, even
    for negative lookups. Positive external reads are also hashed by Recorded."""
    paths = {env.get(k) for k in ("TEXMFVAR", "TEXMFCACHE", "XDG_CACHE_HOME")}
    if len(paths) != 1 or not all(paths):
        return None
    base = Path(paths.pop())
    if not base.is_absolute() or not base.is_dir() or base.resolve() != base:
        return None
    snapshot = {}
    for root, dirs, files in os.walk(base, onerror=raise_error):
        for name in dirs+files:
            path = Path(root)/name
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                return None
            st = path.stat()
            snapshot[path] = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    return snapshot or None


def raise_error(exc):
    raise exc


class Initial(NamedTuple):
    workspace: tuple
    command: tuple
    env: dict
    files: dict
    cache: dict


class ConvergenceLedger(prior.Ledger):
    """One extra live parent. Valid only across passes of the first revision.
    Rust continues to decide all non-initial body reuse, including aux changes."""
    saved = False
    first = None

    @staticmethod
    def key(folder, command, env, files):
        try:
            cache = cache_stamp(env)
            if cache:
                st = folder.stat()
                return Initial((folder, st.st_dev, st.st_ino), tuple(command), dict(env), dict(files), cache)
        except OSError:
            pass
        return None

    def select(self, folder, command, env, files):
        level = super().select(folder, command, env, files)
        if not self.saved:
            if self.step(5) != 1 or prior.study.g.auxiliary(folder):
                self.first = None
            else:
                self.first = self.key(folder, command, env, files)
            return level
        # Once an edit occurs or any dependency changes, this root stays
        # dormant until the regular holders are retired. No undo can revive it.
        if self.first and self.first != self.key(folder, command, env, files):
            self.first = None
        if not level and self.first is None:
            return 0
        return level+1

    def seed(self, pos):
        prior.need(not self.saved and self.first is not None and
                   0 < pos <= len(self.first.files[self.first.command[-1]]), "Invalid initial prefix")
        self.saved = True
        return 1

    def save(self, *args):
        level, reads = super().save(*args)
        return level+int(self.saved), reads


class WithCache(Recorded):
    def __init__(self, folder, env, stem, command):
        super().__init__(folder, env, stem, command)
        self.cache = cache_stamp(env)
        if not self.cache:
            raise ValueError("Cannot identify cache namespace")


class Startup(Project):
    ledger_type = ConvergenceLedger
    observe = WithCache

    def preflight(self, folder, env, entry, files):
        why = super().preflight(folder, env, entry, files)
        if why and (why != "no-aux" or self.observed or prior.study.g.auxiliary(folder)):
            return why
        try:
            stamp = cache_stamp(env)
        except OSError:
            return "cache-unavailable"
        if not stamp:
            return "empty-or-open-cache"
        if self.observed and self.observed.cache != stamp:
            return "cache-changed"
        return None

    def launch(self, command, folder, env):
        initial = self.ledger.first is not None
        super().launch(command, folder, dict(env, NOVATEX_CONVERGE=str(int(initial))))
