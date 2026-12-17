# SPDX-License-Identifier: GPL-2.0-or-later
"""In-process owner for anonymous V2 channels. No persistence or snapshot import."""
import os
import sys


# Linux UAPI <linux/fcntl.h>. Some CPython builds omit the symbolic names.
SEALS = 0x01 | 0x02 | 0x04 | 0x08  # seal, shrink, grow, write


def seal(fd):
    import fcntl
    fcntl.fcntl(fd, getattr(fcntl, "F_ADD_SEALS", 1033), SEALS)


def sealed(fd):
    import fcntl
    return fcntl.fcntl(fd, getattr(fcntl, "F_GET_SEALS", 1034)) == SEALS


class Session:
    """One serial project. No lease is handed out twice or kept after failure."""

    def __init__(self, modules):
        if sys.platform != "linux" or not hasattr(os, "memfd_create"):
            raise ValueError("Anonymous V2 state requires Linux memfd")
        if not set(modules) <= set("ABCD"):
            raise ValueError("Unknown V2 module")
        self.modules = modules
        self.base = None
        self.busy = False
        self.closed = False

    def __enter__(self):
        if self.closed or self.busy:
            raise ValueError("Expired or busy session")
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        self.closed = True
        self.busy = False
        if self.base is not None:
            os.close(self.base)
            self.base = None

    def begin(self, env):
        if self.closed or self.busy:
            raise ValueError("Expired or busy session")
        self.busy = True
        cfg = {k: v for k, v in env.items() if not k.startswith("NOVATEX_V2_")}
        cfg.update({"NOVATEX_V2_"+key: "1" for key in self.modules})
        fds = []
        if "B" in self.modules:
            if self.base is None:
                self.base = os.memfd_create("novatex-v2-base", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
            elif not sealed(self.base):
                raise ValueError("Lost immutable format")
            cfg["NOVATEX_V2_BASE"] = str(self.base)
            fds.append(self.base)
        return cfg, tuple(fds)

    def finish(self):
        if not self.busy or self.closed:
            raise ValueError("Invalid session state")
        if self.base is not None and (not sealed(self.base) or os.fstat(self.base).st_size <= 0):
            raise ValueError("Format did not seal")
        self.busy = False

    def resident_bytes(self):
        return 0 if self.base is None else os.fstat(self.base).st_size
