# SPDX-License-Identifier: GPL-2.0-or-later
"""Checkpoint host for closed, reviewed distribution trees and private inputs."""
import json
import re
from pathlib import Path
from time import monotonic_ns as clock

if __package__:
    from . import continuation as cp, source_effects, verify_arena, verify_inflate
else:
    import continuation as cp
    import source_effects
    import verify_arena
    import verify_inflate

need = cp.prior.need
EVENTS = ("lines physical active expansions internals extensions callbacks registrations "
          "opens writes captures lua_chunks").split()


class Witness(cp.Startup):
    """No ambient opt-in. Only a caller with a verified lab may acquire a holder."""
    effects = staticmethod(source_effects.unsafe)

    def __init__(self, directory, stock, *, bodies=False, inflate=False, reviewed=False, timeout=90):
        super().__init__(directory, stock, bodies=bodies, timeout=timeout)
        self.inflate = inflate
        self.reviewed = reviewed
        self.audit = json.loads((directory/"build.json").read_text())["audit"]
        self.format = None

    def preflight(self, folder, env, entry, files):
        if not self.reviewed:
            return "unreviewed"
        # Project-local code cannot inherit the distribution's trust.
        if any(Path(n).suffix in (".sty", ".cls", ".def", ".ltx") and
               not re.fullmatch(rb"\s*(?:\\ProvidesPackage\{[a-zA-Z0-9/-]+\}\s*)?"
                                rb"(?:\\newcommand\{\\[a-zA-Z]+\}|\\def\\[a-zA-Z]+)"
                                rb"\{[a-zA-Z0-9 ]+\}\s*", data) for n, data in files.items()):
            return "local-package"
        return super().preflight(folder, env, entry, files)

    def full_engine(self, command, why):
        self.token_only = self.reviewed and self.bodies and why == "no-aux"
        if self.inflate and self.reviewed and why in (
                "dynamic", "dynamic-auxiliary", "unknown-output", "empty-or-open-cache",
                "no-aux", "font-changed", "cache-changed"):
            self.full_z = True
            return command[0]
        return command[0] if self.token_only else self.stock

    def local_source(self, identity):
        return identity in self.local

    def receive(self):
        while True:
            msg = super().receive()
            if not msg:
                return msg
            if msg[0] == "SOURCE":
                need(len(msg) == 3, "Missing input identity")
                self.channel.sendall(b"Y" if self.local_source(tuple(map(int, msg[1:]))) else b"N")
                return msg
            if msg[0] == "DENY":
                need(len(msg) == 2 and not self.denied, "Invalid revocation")
                self.denied = msg[1]
            elif msg[0] == "EVENTS":
                need(self.audit and len(msg) == 1+len(EVENTS) and not self.events, "Invalid event report")
                self.events = dict(zip(EVENTS, map(int, msg[1:])))
            else:
                need(not self.denied or msg[0] not in ("SEED", "SAVE"), "Save after revocation")
                return msg

    def run(self, *args):
        self.local = args[-1].names
        self.launched = True
        sample, raw, end = super().run(*args)
        if self.denied:
            # The worker finished its one execution. The first effect had
            # already closed the C save gate. No earlier parent may re-enter.
            before = clock()
            self.close()
            sample["guard"] += clock()-before
            sample.update(retired=self.denied)
            if not sample["resume"]:
                sample["reason"] = "unknown-output" if self.denied == "unknown-output" else "dynamic"
        if self.audit:
            need(self.events and min(self.events[k] for k in ("lines", "physical", "expansions")) > 0,
                 "No executed input")
            sample["events"] = self.events
        return sample, raw, end

    def __call__(self, command, folder, env, stem, files):
        self.denied, self.events = None, None
        self.full_z = self.launched = self.token_only = False
        if self.inflate and self.reviewed:
            env = dict(env, NOVATEX_INFLATE="1")
        sample, raw, end = super().__call__(command, folder, env, stem, files)
        resumed = bool(sample["resume"])
        loader = self.inflate and (self.launched or self.full_z)
        sample["candidate"] = self.launched or self.full_z or self.token_only
        sample["kernel"] = (self.launched and self.bodies) or self.token_only
        sample["loader"] = "inherited" if loader and resumed else "fresh" if loader else "off"
        if self.audit:
            need((b"NVINFLATE " in raw) == loader and (b"NVSPAN " in raw) == sample["kernel"],
                 "Unexpected candidate mode")
            if loader:
                fmt = verify_inflate.decode(raw)
                if resumed:
                    need(self.format == fmt, "Missing inherited loader prefix")
                else:
                    self.format = sample["inflate"] = fmt
                    peak, = [s for s in raw.splitlines() if s.startswith(b"NVBUFFERS ")]
                    src, dst, pre, high = map(int, peak.split()[1:])
                    need(src >= fmt[0] and dst >= fmt[1] and high >= pre > 0, "Impossible format peak")
                    sample["buffers"] = [src, dst, pre, high]
            if "spans" in sample:
                sample["arena"] = verify_arena.decode(raw)
        else:
            need(not any(k in raw for k in (b"NVARENA ", b"NVINFLATE ", b"NVSPAN ")), "Probe in timing")
        return sample, raw, end


class Reviewed(Witness):
    def __init__(self, directory, stock, *, bodies=False, inflate=True, timeout=90):
        super().__init__(directory, stock, bodies=bodies, inflate=inflate, reviewed=True, timeout=timeout)
