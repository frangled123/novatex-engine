# SPDX-License-Identifier: GPL-2.0-or-later
"""One-shot negative decisions for a private, supervised Linux workspace.

A hint has no authority over the ledger or over a running process. It can
only choose a new, descriptor-free process instead of attempting a save.
"""
from hashlib import sha256
import os
from pathlib import Path
from time import monotonic_ns as clock

if __package__:
    from . import dependencies as dep, verify_native24, verify_unicode24
else:
    import dependencies as dep
    import verify_native24
    import verify_unicode24

need = dep.need
NATIVE = dict(NOVATEX_LAYOUT="1", NOVATEX_UNICODE="1", NOVATEX_FUSED="1")
FULL = {"dynamic", "unknown-output", "dynamic-auxiliary", "empty-or-open-cache",
        "no-aux", "font-changed", "cache-changed", "previous-denial"}


def negative_key(folder, env, command, files, stop, observed=None):
    """Scope only *negative* evidence. Include namespaces, writable cache,
    aux state and observed external files. Never retain user buffers here."""
    entry = command[-1]
    if not 0 < stop <= len(files[entry]):
        return None
    try:
        stamp = dep.cp.cache_stamp(env)
        if not stamp:
            return None
        project = {k: sha256(v if k != entry else v[:stop]).digest() for k, v in files.items()}
        stem = Path(entry).stem
        aux = {ext: dep.original.identity(folder/(stem+ext)) for ext in (".aux", ".toc", ".out", ".fls")
               if (folder/(stem+ext)).exists()}
        if ".fls" not in aux:
            return None
        if observed is None:
            record = (folder/(stem+".fls")).read_text().splitlines()
            log = (folder/(stem+".log")).read_text(errors="replace")
            paths = {str(command[0]), *(s[6:] for s in record if s.startswith("INPUT ")),
                     *dep.original.review_texmf.FONT.findall(log.replace("\n", ""))}
        else:
            # The caller removes the disposable log before invoking us.
            # Re-stat the previously observed files, including fonts named
            # only there. The independent recorder identity must still match.
            paths = observed
        external = {}
        for name in paths:
            path = Path(os.path.abspath(folder/name))
            if not path.is_relative_to(folder):
                external[path] = dep.stamp(path.stat())
        return (folder, dep.folder_id(folder), tuple(command), dict(env), dep.original.scope(env),
                project, stamp, aux, external)
    except (ValueError, OSError):
        return None


class Adaptive(dep.Efficient):
    last_fonts = None
    native = NATIVE

    def counters(self, raw):
        record = [verify_native24.layout_record(raw), verify_unicode24.conversions(raw)]
        line, = [r for r in raw.splitlines() if r.startswith(b"NVFUSED ")]
        return record, list(map(int, line.split()[1:]))

    def __init__(self, directory, stock, *, bodies=False, inflate=False, timeout=90, adapt=True):
        need(not bodies and not inflate, "Select legacy K/Z through the original control")
        super().__init__(directory, stock, timeout=timeout, inflate=False)
        self.adapt, self.hint = adapt, None

    def receive(self):
        msg = super().receive()
        if self.denied and "@" in self.denied:
            reason, _, pos = self.denied.partition("@")
            need(self.adapt and reason and pos.isdigit() and int(pos) > 0, "Invalid denial position")
            self.denied, self.stop = reason, int(pos)
        return msg

    def preflight(self, folder, env, entry, files):
        # The full existing gate runs even when the latest execution retired.
        why = super().preflight(folder, env, entry, files)
        hint, self.hint = self.hint, None
        if why:
            self.choice = "refused"
            return why
        # A denial can already have discarded every live parent. Keep
        # observing local font identity across a one-shot full execution,
        # including inputs served by the writable font cache without OPEN.
        try:
            fonts = dep.cp.font_inputs(folder, files)
        except (OSError, ValueError):
            self.last_fonts = None
            self.choice = "refused"
            return "font-lost"
        old, self.last_fonts = self.last_fonts, (folder, fonts) if fonts else None
        if old is not None and old[0] == folder and old[1] != fonts:
            self.choice = "refused"
            return "font-changed"
        if hint is not None:
            start = clock()
            stop, prior, reason = hint
            self.choice = "recheck"
            if (not self.points and not self.proc and not self.observed and
                    prior == negative_key(folder, env, self.command, files, stop, prior[-1])):
                self.choice, self.predictor = "full", reason
            self.selection += clock()-start
            if self.choice == "full":
                return "previous-denial"

    def full_engine(self, command, why):
        if why in FULL:
            self.full_z = True  # Witness records a candidate, with the Z decoder disabled.
            return command[0]
        return self.stock

    def __call__(self, command, folder, env, stem, files):
        need(not any(k in env for k in ("NOVATEX_CHECKPOINT_FD", "NOVATEX_CHECKPOINT_ENTRY",
                                         "NOVATEX_CONVERGE", "NOVATEX_ADAPTIVE")), "Inherited holder")
        self.stop, self.selection, self.predictor = 0, 0, None
        self.command, self.choice = command, "try" if self.adapt else "fixed"
        flags = dict(env, **self.native)
        if self.adapt:
            flags["NOVATEX_ADAPTIVE"] = "1"
        try:
            sample, raw, end = super().__call__(command, folder, flags, stem, files)
            if self.adapt and self.stop and sample.get("retired"):
                need(not self.points and not self.proc, "Denial retained a holder")
                start = clock()
                key = negative_key(folder, dict(flags, NOVATEX_BOOT="1"), command, files, self.stop)
                if key is not None:
                    self.hint = (self.stop, key, sample["retired"])
                extra = clock()-start
                self.selection += extra
                sample["guard"] += extra
                sample["ns"] += extra
                end += extra
            if self.choice == "full":
                need(not sample["resume"] and not sample.get("saved") and not self.points and
                     sample["reason"] == "previous-denial", "Unexpected negative-path state")
            sample.update(choice=self.choice, select_ns=self.selection, cause=self.predictor,
                          stop=self.stop, layout=sample["startup"])
            if sample["candidate"]:
                need(not any(x in raw for x in (b"NovaTeX layout fallback", b"NovaTeX Unicode fallback",
                                                b"NovaTeX fused fallback")), "Unexpected native fallback")
                if self.audit:
                    record, sample["dispatch"] = self.counters(raw)
                    if sample["resume"]:
                        need(record == self.prefix, "Unowned startup record")
                    else:
                        self.prefix = sample["init"] = record
            if not self.audit or not sample["candidate"]:
                need(not any(x in raw for x in (b"NVLAYOUT ", b"NVUNICODE ", b"NVFUSED ")), "Stray probe")
            return sample, raw, end
        except BaseException:
            self.hint = None
            self.close(abort=True)
            raise
