# SPDX-License-Identifier: GPL-2.0-or-later
"""Private, immutable copies of the three reviewed distribution overlays. Linux only."""

import os
from pathlib import Path
import shutil
import subprocess
import time

if __package__:
    from . import build_twins as native, lua_trace
else:
    import build_twins as native
    import lua_trace

need = lua_trace.need
clock = time.monotonic_ns
TREE = "fc8c490c364f9d07d77e69247dd4b1e0756607e84b987e337fd57f6c93a5abfc"
MK = "b95116eb60282e3b610816672bb2d0c7f296513cdab3644067d3ad2514b95a01"


def roots(home):
    need(home.startswith("{") and home.endswith("}"), "Expected reviewed TEXMFHOME")
    paths = tuple(map(Path, home[1:-1].split(",")))
    need(len(paths) == 3 and all(p.is_absolute() and p.is_dir() and p.resolve() == p
                                for p in paths), "Missing or aliased resource tree")
    return paths


def inventory(dirs, indexed=False):
    listing = {}
    for i, base in enumerate(dirs):
        for p in sorted(base.rglob("*")):
            name = p.relative_to(base).as_posix()
            if indexed and name == "ls-R":
                continue
            need(name != "ls-R" and ":" not in name and "\n" not in name, "Unreviewed entry")
            if p.is_symlink():
                target = os.readlink(p)
                need(not Path(target).is_absolute() and not p.exists(), "Changed link")
                tag = ("missing", target)
            elif p.is_dir():
                tag = ("directory",)
            else:
                need(p.is_file(), "Not a regular file")
                tag = ("file", p.stat().st_size, native.sha(p))
            listing[f"{i}/{name}"] = tag
    return listing


def manifest(dirs, indexed=False):
    listing = inventory(dirs, indexed)
    need(lua_trace.digest(listing) == TREE, "Unexpected distribution resources")
    return listing


def merge(sources, target):
    """The two private layouts may share immutable files, never an installed inode."""
    target.mkdir(parents=True)
    owners = {}
    for i, base in enumerate(sources):
        for src in sorted(base.rglob("*")):
            name = src.relative_to(base)
            dst = target / name
            if not src.is_symlink() and src.is_dir():
                dst.mkdir(exist_ok=True)
                continue
            need(name not in owners, "Duplicate relative name")
            owners[name] = i
            if src.is_symlink():
                dst.symlink_to(os.readlink(src))
                need(not dst.exists(), "Link now resolves")
            else:
                os.link(src, dst)
    return owners


def index(dirs, work, env):
    mk = Path(shutil.which("mktexlsr", path=env["PATH"]))
    need(native.sha(mk) == MK, "Different mktexlsr")
    previous = {}
    for root in dirs:
        db = root / "ls-R"
        need(root.resolve().is_relative_to(work) and not root.is_symlink() and not db.is_symlink(),
             "Private directory required")
        root.chmod(0o700)
        if db.exists():
            # The pinned script silently skips non-writable databases with status zero.
            need(db.is_file() and db.stat().st_nlink == 1, "Not a private database")
            previous[db] = db.stat().st_ino
            db.chmod(0o600)
    t = clock()
    p = subprocess.run([mk, *dirs], cwd=work, check=True, timeout=120, env=env,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    elapsed = clock() - t
    need(not p.stderr, "Indexing reported a warning")
    sizes = []
    for root in dirs:
        db = root / "ls-R"
        need(db.is_file() and not db.is_symlink() and db.read_bytes().startswith(b"% ls-R"),
             "Database not generated")
        need(db.stat().st_ino != previous.get(db), "Database was not replaced")
        db.chmod(0o400)
        root.chmod(0o500)
        sizes.append(db.stat().st_size)
    return [elapsed, sum(sizes)]


def variable(env, key, cwd):
    return subprocess.check_output(["kpsewhich", "--progname=lualatex", "--engine=luahbtex", key],
                                   env=env, cwd=cwd, timeout=20, text=True).strip()


def listing(env, cwd):
    return variable(env, "--show-path=lua", cwd).split(":")


def configure(env, work, mirrors, bundle):
    # Leave the variable project and ordinary user search path alone. Only the
    # private snapshot is ever searched through the database alone.
    def indexed(trees, home):
        marked = ",".join("!!"+str(p) for p in trees)
        db = variable(env, "--var-value=TEXMFDBS", work)
        need(db.startswith("{!!") and db.endswith("}"), "Unexpected distribution database list")
        e = dict(env, TEXMFHOME=home)
        search = variable(e, "--var-value=TEXMF", work)
        slot = ",!!"+e["TEXMFLOCAL"]+","
        need(search.count(slot) == 1, "Unknown local tree priority")
        return dict(e, TEXMF=search.replace(slot, ","+marked+slot),
                    TEXMFDBS="{"+marked+","+db[1:])

    recursive = "{"+",".join(map(str, mirrors))+"}"
    empty = str(work / "home/texmf")
    # B replaces the same slot in R, without introducing an additional empty tree.
    b = indexed(mirrors, empty)
    need(b["TEXMF"].count(empty+",") == 1, "Unexpected home")
    b.update(TEXMF=b["TEXMF"].replace(empty+",", ""), TEXMFHOME=recursive)
    return dict(A=env, A2=env, R=dict(env, TEXMFHOME=recursive), B=b,
                C=indexed([bundle], empty), bare=dict(env, TEXMFHOME=empty))


def freeze(base):
    for path in base.rglob("*"):
        if not path.is_symlink():
            path.chmod(0o500 if path.is_dir() or os.access(path, os.X_OK) else 0o400)
    base.chmod(0o500)


class Trees:
    def __init__(self, env, work):
        self.work = work
        self.original = roots(env["TEXMFHOME"])
        self.mirrors = tuple(work / p for p in ("plain/texmf", "tree/usr/share/texlive/texmf-dist",
                                                "tree/usr/share/texmf"))
        self.bundle = work / "merged/usr/share/texlive/texmf-dist"
        t = clock()
        self.catalog = manifest(self.original)
        self.cost = dict(approve=clock()-t)
        t = clock()
        for src, dst in zip(self.original, self.mirrors):
            shutil.copytree(src, dst, symlinks=True)
        self.cost["copy"] = clock()-t
        t = clock()
        manifest(self.mirrors)
        for p in self.mirrors:
            freeze(p)
        self.cost["verify"] = clock()-t
        t = clock()
        self.owners = merge(self.mirrors, self.bundle)
        self.verify_merge(False)
        freeze(self.bundle)
        self.cost["merge"] = clock()-t
        self.cost["B"] = index(self.mirrors, work, env)
        self.cost["C"] = index([self.bundle], work, env)
        self.arms = configure(env, work, self.mirrors, self.bundle)
        self.settings = env

    def verify_merge(self, indexed):
        data = inventory([self.bundle], indexed)
        for key, tag in data.items():
            name = Path(key[2:])
            if tag[0] != "directory":
                need(self.catalog[f"{self.owners[name]}/{name}"] == tag, "Changed merged input")
        need(len(self.owners) == sum(t[0] != "directory" for t in data.values()), "Merged inventory")

    def finish(self):
        manifest(self.original)
        manifest(self.mirrors, True)
        self.verify_merge(True)

    def maintenance(self):
        # Separate stock mktexlsr costs on a second full copy after all TeX runs.
        files = [d / "ls-R" for d in (*self.mirrors, self.bundle)]
        before = [native.sha(f) for f in files]
        costs = dict(B_update=index(self.mirrors, self.work, self.settings),
                     C_update=index([self.bundle], self.work, self.settings))
        need([native.sha(f) for f in files] == before, "Static database changed")
        return costs

    def identity(self, path, mode):
        for group in (self.original, self.mirrors):
            for i, root in enumerate(group):
                if path.is_relative_to(root):
                    name = path.relative_to(root)
                    need(group is self.original or mode in ("R", "B"), "Wrong distribution root")
                    return self.checked(i, name, path), group is self.original and mode in ("R", "B", "C")
        if path.is_relative_to(self.bundle):
            need(mode == "C", "Unexpected merged input")
            name = path.relative_to(self.bundle)
            return self.checked(self.owners[name], name, path), False
        # Compare full external identities locally. Publish only aggregate hashes.
        return ("external", str(path), native.sha(path)), False

    def checked(self, i, name, path):
        tag = self.catalog[f"{i}/{name}"]
        need(tag[0] == "file" and native.sha(path) == tag[2], "Changed selected resource")
        return ("overlay", i, name.as_posix(), tag[2])
