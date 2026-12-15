# SPDX-License-Identifier: GPL-2.0-or-later
"""A cooperating writer with an optional in-memory draft and a strict PDF sink."""

from concurrent.futures import ThreadPoolExecutor

if __package__:
    from . import rolling
else:
    import rolling

c = rolling.c
clock, elapsed, require = rolling.clock, rolling.elapsed, rolling.require


def resources(folder):
    """Absolute paths stay local. Include recorded Lua cache inputs, not only .sty files."""
    return c.once.dependencies(folder)


def validate_bytes(folder, row, sources, dependencies):
    pdf = (folder / "main.pdf").read_bytes()
    require(c.bench.sha(pdf) == row["pdf_sha256"], "Inspected PDF changed")
    require(all((folder / name).read_bytes() == data for name, data in sources.items()),
            "Input revision changed")
    require(c.bench.auxiliary_state(folder) == row["aux"], "Unstable references")
    require(resources(folder) == dependencies and
            c.bench.measurements.digest(c.bench.measurements.tex_inputs(folder)) == row["manifest_sha256"],
            "Changed resource or read order")
    return pdf


def compare(entry, report, evidence):
    c.replay.compare(entry, report, evidence, "clean", ["session"])
    trial, clean = (entry["builds"][name] for name in ("session", "clean"))

    def order(row):
        return [k for k in row["local_order"] if k in entry["source_sha256"]]

    require(trial["glyphs"] == clean["glyphs"] and order(trial) == order(clean)
            and trial.get("events") == clean.get("events"), "Changed glyphs, inputs or writes")


class Editor:
    """Each edit has its own clean reference. No other benchmarks block publication."""
    def __init__(self, root, paths, manager, report, *, retained=False, check_engine=None, adaptive=False):
        root.mkdir()
        self.root, self.paths, self.report = root, paths, report
        self.retained = retained
        self.check_engine = check_engine
        self.state = rolling.Rolling(root, paths, None if retained else manager)
        self.pub = c.publication.Publication(root / "verified")
        self.previous = {}
        self.aux = {}
        self.dependencies = None
        self.graph = None
        self.adaptive = adaptive
        self.streak = 0
        self.debt_ms = 0
        self.cooldown = 0

    def close(self):
        self.state.close()

    def prepare(self, files, candidate, entry):
        if self.adaptive:
            if self.debt_ms > 0:
                self.cooldown = 3
                self.debt_ms = 0
                self.streak = 0
            if self.cooldown:
                entry["deferred"] = "unrecovered-setup"
                self.cooldown -= 1
                return
            if self.streak < 2:
                entry["deferred"] = "await-stable-tree"
                return
        self.state.arm(files, candidate, entry, self.report)
        if self.adaptive and self.state.worker:
            self.debt_ms = entry["prepare"]["total_ms"]
            self.full_ms = entry["prepare"]["engine_ms"]

    def build(self, files, folder, row):
        if self.retained or (self.adaptive and self.previous and self.state.worker is None
                             and not c.decline(self.previous, files)):
            folder.mkdir()
            for name, data in self.aux.items():
                (folder / ("main" + name)).write_bytes(data)
            row["decision"] = "retained"
            if not self.retained:
                row.update(decision="fallback", reason="deferred-retained")
            return c.full(self.paths, folder, files, row, retained=bool(self.previous))
        if not self.previous:
            row["decision"] = "first"
            return c.full(self.paths, folder, files, row, candidate=True)
        return self.state.compile(files, folder, row)

    def edit(self, label, sources, *, preview=None, deadline_ns=None, validate=None, overlap=False):
        start = clock()
        files = dict(sources)
        c.check_files(files)
        request = self.pub.begin(files, deadline_ns=deadline_ns)
        entry = c.provenance(self.previous, files, label)
        entry.update(request=request.number, published=False, preview_ms=None)
        self.report["edits"].append(entry)
        work = self.root / str(request.number)
        work.mkdir()
        pool = None

        def reference():
            t = clock()
            result = {}
            folder = c.full(self.paths, work / "clean", files, result)
            result["build_ms"] = elapsed(t)
            return folder, result

        try:
            self.pub.current(request)
            if self.check_engine:
                self.check_engine()
            # Only overlap two isolated compilations of a previously settled
            # project. PDF readers and the publication sink stay single-threaded.
            entry["overlap"] = bool(overlap and self.previous and not c.decline(self.previous, files))
            if entry["overlap"]:
                pool = ThreadPoolExecutor(max_workers=1)
                pending = pool.submit(reference)
            entry["request_ms"] = elapsed(start)
            dirs, evidence, deps = {}, {}, {}
            for role in ("session", "clean"):
                t = clock()
                if role == "session":
                    row = entry["builds"][role] = {}
                    folder = self.build(files, work / role, row)
                    if row["decision"] == "hit":
                        deps[role] = resources(folder)
                    if role in deps and deps[role] != self.dependencies:
                        self.close()
                        del deps[role]
                        row.clear()
                        row.update(decision="fallback", reason="resource-set-changed",
                                   rejected_ms=elapsed(t), rejected_passes=1)
                        folder = c.full(self.paths, work / "session", files, row)
                    row["build_ms"] = elapsed(t)
                else:
                    folder, row = pending.result() if pool else reference()
                    entry["builds"][role] = row
                    entry["reference_wait_ms"] = elapsed(t)
                dirs[role] = folder
                t = clock()
                evidence[role] = []
                c.sample(folder, files, row, self.report, evidence[role])
                if role not in deps:
                    deps[role] = resources(folder)
                if validate:
                    validate(files, folder, row)
                row["inspect_ms"] = elapsed(t)
                self.pub.current(request)
                if role == "session" and row["decision"] == "hit":
                    names = c.graph(files)
                    require(self.dependencies == deps[role] and names and row["local_order"] ==
                            ["main.tex", "main.aux", "body.tex", *names, "main.aux"],
                            "Parent resources or input order changed")
                    if preview:
                        if self.check_engine:
                            self.check_engine()
                        data = validate_bytes(folder, row, files, deps[role])
                        self.pub.current(request)
                        entry["preview_ms"] = elapsed(start)
                        preview(c.publication.Preview(request, data))
                        self.pub.current(request)
            t = clock()
            compare(entry, self.report, evidence)
            require(deps["session"] == deps["clean"], "Different physical resources")
            entry["compare_ms"] = elapsed(t)
            candidate = dirs["session"]
            row = entry["builds"]["session"]
            graph = entry["graph"] = c.dependency_graph(files, candidate)
            entry["affected"] = c.affected(self.graph, graph, entry["changed"])
            if row["decision"] == "hit":
                require(graph and self.graph and graph["targets"] == self.graph["targets"],
                        "Unstable cross-chapter reference")
            next_aux = {s: (candidate / ("main" + s)).read_bytes() for s in row["aux"]}

            def recheck():
                before = clock()
                if self.check_engine:
                    self.check_engine()
                for name, directory in dirs.items():
                    validate_bytes(directory, entry["builds"][name], files, deps[name])
                entry["recheck_ms"] = elapsed(before)

            t = clock()
            self.pub.commit(request, entry, candidate, validate=recheck)
            entry.update(published=True, publish_ms=elapsed(t), published_ms=elapsed(start))
            if self.adaptive:
                stable = self.previous and not c.decline(self.previous, files)
                self.streak = self.streak + 1 if stable else int(bool(c.graph(files)))
                if row["decision"] == "hit":
                    self.debt_ms = max(0, self.debt_ms + row["build_ms"] - self.full_ms)
                    if row["build_ms"] >= self.full_ms:
                        self.close()
                        self.cooldown = 3
                        entry["retired"] = "no-estimated-saving"
                entry["estimated_debt_ms"] = round(self.debt_ms, 3)
            self.previous, self.aux, self.graph = files, next_aux, graph
            if row.get("decision") != "hit" and not self.retained:
                self.prepare(files, candidate, entry)
                self.dependencies = deps["session"] if self.state.worker else None
            return entry
        except BaseException:
            self.pub.cancel(request)
            self.close()
            raise
        finally:
            if pool:
                pool.shutdown(wait=True)
            entry["total_ms"] = elapsed(start)
