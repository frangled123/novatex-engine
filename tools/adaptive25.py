# SPDX-License-Identifier: GPL-2.0-or-later
"""A bounded negative hint. Never restore on the strength of a prediction."""
from time import monotonic_ns as clock

if __package__:
    from . import adaptive24 as old, verify_bulk25 as bulk
else:
    import adaptive24 as old
    import verify_bulk25 as bulk

need = old.need


def equivalent(before, after):
    """Only a just-finished clean process may rewrite the recorder and auxiliary files.
    Compare their actual bytes and rebind the exact identities for the next preflight.
    """
    if not before or not after or before[:-2] != after[:-2] or before[-1] != after[-1]:
        return False
    a, b = before[-2], after[-2]
    return (".fls" in a and a.keys() == b.keys() and
            all(a[k][2] == b[k][2] and a[k][-1] == b[k][-1] for k in a))


class Bounded(old.Adaptive):
    native = dict(NOVATEX_LAYOUT="1", NOVATEX_BULK="1")
    second = False

    def counters(self, raw):
        record = bulk.receipt(raw)
        need(not any(tag in raw for tag in (b"NVFUSED ", b"NVUNICODE ")), "Unexpected U/F")
        return record, record[1]

    def __call__(self, command, folder, env, stem, files):
        need(not any(k.startswith("NOVATEX_") for k in env), "Ambient experimental setting")
        hint, extended = self.hint, self.second
        self.second = False
        try:
            sample, raw, end = super().__call__(command, folder, env, stem, files)
            need(b"NovaTeX bulk fallback" not in raw and
                 (b"NVBULK " in raw) == (self.audit and sample["candidate"]), "Wrong sparse reader")
            extra = 0
            if sample["choice"] == "full" and not extended:
                # Already completed in a new process, without a checkpoint.
                # Only a second refusal is allowed. The following request
                # will always return to the normal gate and budget.
                start = clock()
                need(hint and not self.proc and not self.points and not self.observed and
                     not sample["resume"] and not sample.get("saved"), "Live state during renewal")
                stop, before, reason = hint
                after = old.negative_key(folder, before[3], command, files, stop)
                if equivalent(before, after):
                    self.hint = (stop, after, reason)
                    self.second = True
                extra = clock()-start
                sample["select_ns"] += extra
                sample["guard"] += extra
                sample["ns"] += extra
                end += extra
            sample["extension"] = [extended, self.second, extra]
            return sample, raw, end
        except BaseException:
            self.hint, self.second = None, False
            self.close(abort=True)
            raise
