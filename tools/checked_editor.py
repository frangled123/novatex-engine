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
    def __init__(self, root, paths, manager, report, *, retained=False, check_engine=None):
        root.mkdir()
        self.root, self.paths, self.report = root, paths, report
        self.retained = retained
        self.check_engine = check_engine
        self.state = rolling.Rolling(root, paths, None if retained else manager)
        self.pub = c.publication.Publication(root / "verified")
        self.previous = {}
        self.aux = {}
        self.dependencies = None

    def close(self):
        self.state.close()

    def prepare(self, files, candidate, entry):
        self.state.arm(files, candidate, entry, self.report)

    def build(self, files, folder, row):
        if self.retained:
            folder.mkdir()
            for name, data in self.aux.items():
                (folder / ("main" + name)).write_bytes(data)
            row["decision"] = "retained"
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
                    row["build_ms"] = elapsed(t)
                else:
                    folder, row = pending.result() if pool else reference()
                    entry["builds"][role] = row
                    entry["reference_wait_ms"] = elapsed(t)
                dirs[role] = folder
                t = clock()
                evidence[role] = []
                c.sample(folder, files, row, self.report, evidence[role])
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
            self.previous, self.aux = files, next_aux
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
