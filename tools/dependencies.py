# SPDX-License-Identifier: GPL-2.0-or-later
"""Holder-scoped validation on private, indexed Linux lab trees."""
import ctypes
import errno
import hashlib
import os
from pathlib import Path
import stat
import struct
from time import monotonic_ns as clock

if __package__:
    from . import verify_boot, continuation as cp, checkpoint_guard as original
else:
    import verify_boot
    import continuation as cp
    import checkpoint_guard as original

need = cp.prior.need
# IN_MODIFY|ATTRIB|CLOSE_WRITE|DELETE_SELF|MOVE_SELF
SELF = 0xc0e
NAMES = 0x3c0
LOST = 0xe000
LIMIT = 48 << 20


def stamp(st):
    return (st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_gid, st.st_nlink,
            st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def folder_id(path):
    s = path.stat()
    need(stat.S_ISDIR(s.st_mode), "Not a directory")
    return stamp(s)[:5]


class Monitor:
    """One inotify instance per active generation. Never remove or recycle
    an individual watch. Once any proof is lost this instance cannot recover."""
    def __init__(self):
        self.lib = ctypes.CDLL(None, use_errno=True)
        self.fd = self.lib.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
        if self.fd < 0:
            raise OSError("No event queue")
        self.bad = False
        self.dirs, self.watches, self.known, self.namespaces = {}, {}, {}, {}
        self.data, self.proofs, self.verified = {}, {}, set()
        self.bytes = 0
        self.stats = metrics()

    def close(self):
        self.bad = True
        if self.fd >= 0:
            fd, self.fd = self.fd, -1
            try:
                os.close(fd)
            except OSError as exc:
                if exc.errno != errno.EBADF:
                    raise
        self.data.clear()
        self.proofs.clear()
        self.bytes = 0

    def drain(self, bootstrap=False, idle=False):
        now = clock()
        try:
            self.consume(bootstrap, idle)
        finally:
            self.stats["events_ns"] += clock()-now

    def consume(self, bootstrap, idle):
        need(not self.bad and self.fd >= 0, "Closed dependency monitor")
        self.bad = True
        need(os.readlink(f"/proc/self/fd/{self.fd}") == "anon_inode:inotify" and
             not os.get_blocking(self.fd), "Lost event descriptor")
        # A lost FD reopened with the same integer must not appear to have
        # continuous coverage. Also reject kernel removal of any live watch.
        with open(f"/proc/self/fdinfo/{self.fd}") as info:
            current = {}
            for line in info:
                if line.startswith("inotify wd:"):
                    fields = dict(s.split(":", 1) for s in line.split()[1:] if ":" in s)
                    need("wd" in fields and "ino" in fields, "Watch map unavailable")
                    current[int(fields["wd"], 16)] = int(fields["ino"], 16)
        need(current == {wd: p[0][1] for wd, p in self.watches.items()}, "Watch set changed")
        transient = {}
        try:
            while True:
                events = os.read(self.fd, 65536)
                need(events, "Disconnected event queue")
                offset = 0
                while offset < len(events):
                    need(offset+16 <= len(events), "Short notification")
                    wd, mask, cookie, size = struct.unpack_from("iIII", events, offset)
                    offset += 16+size
                    need(offset <= len(events) and not mask & LOST and wd in self.watches,
                         "Incomplete notifications")
                    # Directory anchors also receive child metadata events.
                    # Only cache directories require the whole namespace.
                    need(size, "Dependency event")
                    if self.watches[wd][1]:
                        # A full launch (including a separate reference
                        # process between requests) probes cache writability.
                        # No disappearing names can be accepted DURING replay.
                        name = events[offset-size:offset].rstrip(b"\0")
                        pair = (wd, name)
                        need((bootstrap or idle) and name and not cookie, "Cache changed")
                        if mask == 0x100 and pair not in transient:
                            leaf = self.namespaces[wd]/os.fsdecode(name)
                            need(leaf not in self.known and not os.path.lexists(leaf), "Changed cache leaf")
                            transient[pair] = 0
                        elif mask == 2 and transient.get(pair) == 0:
                            pass
                        elif mask == 8 and transient.get(pair) == 0:
                            transient[pair] = 1
                        elif mask == 0x200 and transient.get(pair) == 1:
                            del transient[pair]
                            self.stats["idle_probes" if idle else "probes"] += 1
                        else:
                            raise ValueError("Unexpected cache mutation")
        except BlockingIOError:
            need(not transient, "Unclosed cache probe")
            self.bad = False

    def watch(self, path, expected, names=False):
        need(not self.bad, "Retired dependency set")
        # IN_MASK_ADD keeps another spelling of the same inode from weakening a watch.
        wd = self.lib.inotify_add_watch(self.fd, os.fsencode(path), SELF | (NAMES if names else 0) | 0x20000000)
        if wd < 0:
            self.bad = True
            raise OSError("Cannot bind dependency")
        before = self.watches.get(wd)
        if before and before[0] != expected[:2]:
            self.bad = True
            raise ValueError("Reused event mapping")
        self.watches[wd] = (expected[:2], bool(names or before and before[1]))
        if names:
            need(self.namespaces.setdefault(wd, path) == path, "Aliased cache directory")

    def directory(self, path, names=False):
        if path in self.dirs and (not names or self.dirs[path][1]):
            return
        if path.parent != path:
            self.directory(path.parent)
        key = folder_id(path)
        self.watch(path, key, names)
        need(key == folder_id(path), "Directory changed during setup")
        self.dirs[path] = (key, names)

    def phase(self, metrics, bootstrap=False):
        self.stats = metrics
        self.verified.clear()
        self.drain(bootstrap)
        since = clock()
        for path, (identity, _) in self.dirs.items():
            need(folder_id(path) == identity, "Directory changed")
        self.stats["directory_ns"] += clock()-since

    def bind(self, folder, files, env):
        self.directory(folder)
        for name in files:
            self.directory((folder/name).parent)
        for item in env.get("TEXINPUTS", "").split(os.pathsep):
            if item not in ("", "."):
                self.directory(Path(item))
        # The overlay uses three prechecked indexed roots. Watch even those
        # indexes which are absent from the TeX recorder.
        roots = cp.prior.study.tree.roots(env["TEXMFHOME"])
        self.indexes = [p/"ls-R" for p in roots]
        for p in self.indexes:
            self.track(p)
        root = Path(env["TEXMFVAR"])
        self.directory(root, True)
        for base, dirs, names in os.walk(root, onerror=cp.raise_error):
            for name in dirs:
                self.directory(Path(base)/name, True)
            for name in names:
                path = Path(base)/name
                need(not path.is_symlink() and path.stat().st_nlink == 1, "Alias in private cache")
                # A writable mapping need not produce an inotify event.
                # Establish the initial image *before* a worker can read it.
                self.content(path, self.track(path))
        self.drain()

    def track(self, path):
        if path in self.known:
            return self.known[path]
        before = stamp(path.stat())
        need(stat.S_ISREG(before[2]), "Unbound dependency")
        self.directory(path.parent)
        self.watch(path, before)
        target = path.resolve(strict=True)
        if target != path:
            self.directory(target.parent)
        need(stamp(path.stat()) == before == stamp(target.stat()), "Dependency remapped")
        self.known[path] = before
        return before

    def compare(self, stream, expected):
        return stream.read() == expected

    def content(self, path, key, executable=False):
        # Only the currently executing inode (ETXTBSY) and read-only
        # distribution inputs outside this user's control can skip reading.
        # Ordinary mutable inputs may have been modified by mmap without a
        # notification or timestamp update. Compare every byte on each side
        # of replay, retaining a bounded private copy or streaming SHA-256.
        if path in self.verified:
            return self.proofs[path][0]
        with path.open("rb") as stream:
            need(stamp(os.fstat(stream.fileno())) == key, "Different open file")
            prior = self.proofs.get(path)
            readonly = executable or (key[3] != os.geteuid() and not os.access(path, os.W_OK))
            if prior and readonly and prior[1]:
                digest = prior[0]
                self.stats["reused_bytes"] += key[6]
            elif prior and path in self.data:
                now = clock()
                need(self.compare(stream, self.data[path]), "Changed writable bytes")
                digest = prior[0]
                self.stats["compared_bytes"] += key[6]
                self.stats["compare_ns"] += clock()-now
            else:
                now = clock()
                h = hashlib.sha256()
                if not prior and not readonly and self.bytes + key[6] <= LIMIT:
                    value = stream.read()
                    need(len(value) == key[6], "Short dependency")
                    h.update(value)
                    self.data[path] = value
                    self.bytes += len(value)
                else:
                    while block := stream.read(262144):
                        h.update(block)
                digest = h.digest()
                self.stats["hash_ns"] += clock()-now
                self.stats["hashed_bytes"] += key[6]
            need(stamp(os.fstat(stream.fileno())) == key == stamp(path.stat()), "Unstable dependency")
        need(not prior or prior[0] == digest, "Changed external content")
        self.proofs[path] = (digest, readonly)
        self.verified.add(path)
        return digest

    def check(self, paths, executable, pid):
        since = clock()
        try:
            key = stamp(os.stat(f"/proc/{pid}/exe"))
            need(stamp(executable.stat()) == key, "Holder executable changed")
            for path in paths:
                self.track(path)
            for path, signature in self.known.items():
                need(signature == stamp(path.stat()), "Dependency identity changed")
                self.content(path, signature, path == executable)
            self.drain()
        finally:
            self.stats["external_ns"] += clock()-since
            self.stats["retained_bytes"] = self.bytes


def metrics():
    return dict.fromkeys(("external_ns", "hash_ns", "compare_ns", "hashed_bytes", "compared_bytes",
                          "reused_bytes", "retained_bytes", "preflight_ns", "bind_ns", "events_ns",
                          "reap_ns", "directory_ns", "physical_files", "probes", "idle_probes"), 0)


class Recorded:
    """Same recorder and private namespace checks as WithCache. Use a single
    verified phase for the post-run check and construction of its successor."""
    def __init__(self, folder, env, stem, command, monitor, holder, stats):
        self.folder, self.monitor, self.pid = folder, monitor, holder
        record = folder/(stem+".fls")
        self.record = original.identity(record)
        self.local_fonts = cp.font_inputs(folder, (p.relative_to(folder).as_posix()
                                                   for p in folder.rglob("*") if p.is_file()))
        self.search = original.scope(env)
        self.cache = cp.cache_stamp(env)
        need(self.cache, "Unobservable writable cache")
        self.order = [line[6:] for line in record.read_text().splitlines() if line.startswith("INPUT ")]
        log = (folder/(stem+".log")).read_text(errors="replace")
        self.fonts = cp.prior.study.FONT.findall(log.replace("\n", ""))
        self.command = Path(command[0])
        self.paths = {Path(os.path.abspath(folder/name)) for name in [str(command[0]), *self.order, *self.fonts]}
        self.paths = {p for p in self.paths if not p.is_relative_to(folder)}
        monitor.check(self.paths, self.command, self.pid)
        stats["physical_files"] = len(monitor.known)

    def valid(self, env):
        try:
            if self.search != original.scope(env):
                return "search-changed"
            self.monitor.phase(self.monitor.stats)
            self.monitor.check(self.paths, self.command, self.pid)
        except (OSError, ValueError):
            return "observation-lost"
        return None


class Efficient(verify_boot.Active):
    """Only the lab caller can choose the event-backed guard."""
    idle_probes = True
    monitor_class = Monitor

    def __init__(self, *args, startup=True, **kwargs):
        self.monitor = None
        self.inside = False
        self.startup_enabled = startup
        self.stats = metrics()
        super().__init__(*args, **kwargs)

    def close(self, abort=False):
        now = clock()
        try:
            super().close(abort)
        finally:
            if not self.inside:
                self.drop()
            self.stats["reap_ns"] += clock()-now

    def drop(self):
        if self.monitor:
            old, self.monitor = self.monitor, None
            old.close()

    def preflight(self, folder, env, entry, files):
        now = clock()
        try:
            why = super().preflight(folder, env, entry, files)
            if why:
                return why
            if self.observed and self.observed.folder != folder:
                return "project-changed"
            if self.observed and self.idle_probes:
                # All parents are stopped. The preceding preflight compared
                # the entire writable namespace. Recheck mutable bytes and all
                # mappings in valid() before sending the first resume command.
                try:
                    self.monitor.drain(idle=True)
                except (ValueError, OSError):
                    return "observation-lost"
            self.settings = env
        finally:
            self.stats["preflight_ns"] += clock()-now

    def watch(self, folder, stem, files, entry):
        now = clock()
        try:
            if self.monitor is None:
                self.monitor = self.monitor_class()
                self.monitor.stats = self.stats
                self.monitor.bind(folder, files, self.settings)
            else:
                for name in files:
                    self.monitor.directory((folder/name).parent)
                self.monitor.drain()
            return super().watch(folder, stem, files, entry)
        except (OSError, ValueError) as exc:
            raise OSError("Lost dependency coverage") from exc
        finally:
            self.stats["bind_ns"] += clock()-now

    def run(self, *args):
        self.inside = True
        try:
            # The ledger may retire a generation before launching another
            # in the same folder. Keep continuous watches across that gap.
            return super().run(*args)
        finally:
            self.inside = False
            if not self.points:
                self.drop()

    def observe(self, folder, env, stem, command):
        if not self.observed:
            self.monitor.phase(self.stats, bootstrap=True)
        return Recorded(folder, env, stem, command, self.monitor, self.points[0]["pid"], self.stats)

    def __call__(self, command, folder, env, stem, files):
        self.stats = metrics()
        if self.monitor:
            self.monitor.stats = self.stats
        execute = super().__call__ if self.startup_enabled else super(verify_boot.Active, self).__call__
        sample, raw, end = execute(command, folder, env, stem, files)
        sample["validation"] = self.stats.copy()
        sample["validation"]["retained_bytes"] = self.monitor.bytes if self.monitor else 0
        return sample, raw, end
