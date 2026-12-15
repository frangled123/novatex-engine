# SPDX-License-Identifier: GPL-2.0-or-later
"""One writer, one immutable input revision per request, no persisted state."""

import re
import shutil

if __package__:
    from . import chapter_replay as c, check_history
else:
    import chapter_replay as c
    import check_history

clock, elapsed = c.CLOCK, c.session.elapsed
require = c.require
LEDGER = c.native.ROOT / "benchmarks/history"
ROLES = ("clean", "retained", "off", "session")


def ledger():
    return {name + ".tex": (LEDGER / ("runoff-" + name + ".tex")).read_bytes()
            for name in ("main", "body")}


def admission(files, history):
    if not history:
        return c.graph(files) is not None
    original = ledger()
    if files.keys() != original.keys() or files["main.tex"] != original["main.tex"]:
        return False
    body = files["body.tex"]
    mark = br"\section{Scale reading}"
    head = original["body.tex"].removesuffix(b"12 grams.\n")
    return any(body.startswith(prefix) and
               re.fullmatch(rb"[0-9]{1,3} grams\.\n", body[len(prefix):])
               for prefix in (head, head.replace(mark, b"\\clearpage\n" + mark)))


class Rolling:
    """A retired parent cannot be resurrected, even by undoing the edit."""
    def __init__(self, root, paths, manager, *, history=False):
        self.root = root
        self.paths = paths
        self.manager = manager
        self.history = history
        self.worker = None
        self.epoch = 0

    def close(self):
        old, self.worker = self.worker, None
        if old:
            old.close()

    def arm(self, files, folder, entry, report):
        self.close()
        if self.manager is None or not admission(files, self.history):
            return
        start = clock()
        a = entry["prepare"] = dict(revision=c.edits.identify(files)["revision"])
        require(a["revision"] == entry["revision"] and entry["differences"] == {},
                "Unverified preparation revision")
        self.epoch += 1
        work = self.root / f"arm-{self.epoch}"
        work.mkdir()
        clean = entry["builds"]["clean"]
        for suffix in clean["aux"]:
            shutil.copyfile(folder / ("main" + suffix), work / ("main" + suffix))
        require(c.bench.auxiliary_state(work) == clean["aux"], "Stale setup auxiliaries")
        worker = c.session.Session(self.manager, self.paths["candidate"], work,
                                   chapters=not self.history, history=self.history)
        try:
            # Obtain the *settled* recorder, even for a one-pass initial build.
            c.full(self.paths, work, files, a, retained=True, candidate=True)
            c.sample(work, files, a, report, [])
            require(not c.bench.differences(clean, a) and a["glyphs"] == clean["glyphs"]
                    and a["manifest_sha256"] == clean["manifest_sha256"], "Changed preparation")
            if not self.history and not c.trusted_seed(work, files):
                raise c.session.Declined("seed-inputs")
            a["start"] = worker.start()
            if self.history:
                check_history.prefix_evidence(work, a["start"])
            self.seed = dict(files)
            self.identity = a["revision"]
            self.worker = worker
            a.update(epoch=self.epoch, decision="ready")
        except c.session.Declined as exc:
            a.update(decision="disabled", reason=str(exc))
        finally:
            if self.worker is not worker:
                worker.close()
            a["total_ms"] = elapsed(start)

    def compile(self, files, folder, row):
        start = clock()
        reason = "disabled" if self.manager is None else "no-worker"
        if self.worker:
            row.update(epoch=self.epoch, prepared_from=self.identity)
            try:
                if self.history:
                    reason = None if admission(files, True) else "prefix-or-effects"
                else:
                    reason = c.decline(self.seed, files)
                if reason:
                    raise c.session.Declined(reason)
                work = self.worker.folder
                c.replay.stage(work, files)
                row["stage_ms"] = elapsed(start)
                row.update(self.worker.replay(), decision="hit")
                row["engine_ms"] = row["ms"]
                return work
            except c.session.Declined as exc:
                reason = str(exc)
                self.close()
                row.update(rejected_ms=elapsed(start), rejected_passes=int(reason in
                           ("rerun-required", "diagnostic", "child-error", "child-memory")))
        row.update(decision="fallback", reason=reason)
        return c.full(self.paths, folder, files, row)


def compare(entry, report, evidence):
    c.compare(entry, report, evidence)
    builds = entry["builds"]
    off, clean = builds["off"], builds["clean"]
    c.check_twins.check_pair(clean, off, report["manifests"], report["build"]["format_sha256"], "off")
    require(not c.bench.compare(clean, off, evidence["clean"], evidence["off"], entry) and clean["glyphs"] == off["glyphs"] and
            clean.get("events") == off.get("events") and
            [k for k in off["local_order"] if k in entry["source_sha256"]] == clean["project_order"],
            "Disabled candidate differs")
    active = builds["session"]
    if active.get("decision") == "hit":
        require(active["local_order"] == builds["retained"]["local_order"], "Stale auxiliary order")


def trace(root, paths, manager, report, revisions, *, history=False, validate=None, discarded=None):
    """Four paths, with separate external audit and observed publication wall time."""
    root.mkdir()
    state = Rolling(root, paths, manager, history=history)
    pub = c.publication.Publication(root / "verified")
    previous = {}
    try:
        for i, (label, files) in enumerate(revisions):
            start = clock()
            c.check_files(files)
            request = pub.begin(files)
            entry = c.provenance(previous, files, label)
            report["edits"].append(entry)
            order = entry["order"] = ROLES[i % 4:] + ROLES[:i % 4]
            entry["request_ms"] = elapsed(start)
            evidence = {}
            for role in order:
                row = entry["builds"][role] = {}
                t = clock()
                if role == "session" and i:
                    old = state.worker.folder if state.worker else None
                    folder = state.compile(files, root / f"retry-{i}", row)
                else:
                    retained = role in ("off", "retained")
                    folder = root / (role if retained else f"{role}-{i}")
                    if retained and i:
                        require(c.bench.auxiliary_state(folder) ==
                                report["edits"][i-1]["builds"][role]["aux"], "Changed retained inputs")
                        for name in previous.keys() - files.keys():
                            (folder / name).unlink()
                        (folder / "main.events").unlink(missing_ok=True)
                    c.full(paths, folder, files, row, retained=retained and i > 0,
                           candidate=role in ("session", "off"))
                    row["decision"] = "first" if role == "session" else role
                row["ready_ms"] = elapsed(t)
                if role == "session":
                    candidate = folder
                    if discarded and row.get("reason") == "rerun-required":
                        discarded(old, row)
                c.sample(folder, files, row, report, evidence.setdefault(role, []))
                if validate:
                    validate(files, folder, row)
                row["verified_ms"] = elapsed(t)
            audit = clock()
            compare(entry, report, evidence)
            entry["compare_ms"] = elapsed(audit)
            commit = clock()
            pub.commit(request, entry, candidate)
            entry["publish_ms"] = elapsed(commit)
            entry["wall_until_publish_ms"] = elapsed(start)
            active = entry["builds"]["session"]
            require(c.native.sha(pub.pdf) == active["pdf_sha256"] !=
                    active.get("discarded", {}).get("pdf_sha256"), "Published stale pass")
            if active["decision"] != "hit":
                state.arm(files, candidate, entry, report)
            entry["wall_total_ms"] = elapsed(start)
            # The independent clean comparison is required before publication.
            # The two extra controls are outside that path, but included in wall time.
            common = sum(entry[key] for key in ("request_ms", "compare_ms", "publish_ms"))
            clean = entry["builds"]["clean"]
            clean["total_ms"] = clean["checked_ms"] = common + clean["verified_ms"]
            common += clean["verified_ms"]
            for role in ("session", "retained", "off"):
                row = entry["builds"][role]
                row["checked_ms"] = common + row["verified_ms"]
                row["total_ms"] = row["checked_ms"] + (entry.get("prepare", {}).get("total_ms", 0)
                                                       if role == "session" else 0)
            print("Rolling", label, active["decision"], active.get("reason", "-"), active.get("epoch", 0),
                  "armed", entry.get("prepare", {}).get("epoch", 0), flush=True)
            previous = dict(files)
    finally:
        state.close()
    return pub
