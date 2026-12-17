# SPDX-License-Identifier: GPL-2.0-or-later
"""Private experiment. Recheck real reads and both successful and missed local searches."""
import hashlib
import os
from pathlib import Path
import stat

if __package__:
    from . import review_texmf
else:
    import review_texmf


def identity(path):
    s = path.stat()
    if not stat.S_ISREG(s.st_mode):
        raise ValueError("Expected regular external dependency")
    with path.open("rb") as stream:
        if hasattr(hashlib, "file_digest"):
            digest = hashlib.file_digest(stream, "sha256")
        else:  # Python 3.10
            digest = hashlib.sha256()
            while block := stream.read(256 * 1024):
                digest.update(block)
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns, digest.digest())


def scope(env):
    """The lab's three immutable indexed distribution roots are independently
    verified on entry and exit. All additional search directories must be
    enumerated in order, including names which did not resolve previously."""
    result = []
    for item in env.get("TEXINPUTS", "").split(os.pathsep):
        if item in ("", "."):
            result.append(item)
            continue
        root = Path(item)
        if not root.is_absolute() or root.is_symlink() or not root.is_dir():
            raise ValueError("Unknown search scope")
        entries = sorted(root.iterdir())
        if any(path.is_symlink() or not path.is_file() for path in entries):
            raise ValueError("Open search scope")
        result.append((item, [(p.name, identity(p)) for p in entries]))
    return result


class Observation:
    def __init__(self, folder, env, stem, command):
        fls = (folder/(stem+".fls")).read_text().splitlines()
        log = (folder/(stem+".log")).read_text(errors="replace")
        self.order = [line[6:] for line in fls if line.startswith("INPUT ")]
        self.fonts = review_texmf.FONT.findall(log.replace("\n", ""))
        self.paths = {}
        self.search = scope(env)
        for name in [str(command[0]), *self.order, *self.fonts]:
            path = Path(os.path.abspath(folder/name))
            if not path.is_relative_to(folder) and path not in self.paths:
                self.paths[path] = identity(path)

    def valid(self, env):
        try:
            if self.search != scope(env):
                return "search-changed"
            if any(identity(p) != signature for p, signature in self.paths.items()):
                return "dependency-changed"
        except (OSError, ValueError):
            return "observation-lost"
        return None


def local_inputs(folder, stem, entry):
    records = (folder/(stem+".fls")).read_text().splitlines()
    seen = [Path(os.path.abspath(folder/line[6:])) for line in records if line.startswith("INPUT ")]
    # A full, independent read of the main input can see beyond the physical
    # refill. Such a frame cannot be keyed by a prefix.
    return seen.count(folder/entry) == 1


class Closes:
    """Never capture after a real close-for-write in this project.

    A closed prefix writer would otherwise disappear from replay. Keep this
    observer independent of the end-to-end write-order oracle.
    """
    def __init__(self, folder):
        import ctypes
        lib = ctypes.CDLL(None, use_errno=True)
        self.fd = lib.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
        if self.fd < 0 or lib.inotify_add_watch(self.fd, os.fsencode(folder), 8) < 0:
            if self.fd >= 0:
                os.close(self.fd)
            raise OSError("Cannot observe writable closes")
        self.closed = False

    def clean(self):
        if not self.closed:
            try:
                self.closed = bool(os.read(self.fd, 65536))
            except BlockingIOError:
                return True
        return False

    def close(self):
        os.close(self.fd)
