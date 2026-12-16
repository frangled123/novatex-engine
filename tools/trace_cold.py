#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Diagnostic entry for ordinary cold passes. Nothing observed here authorizes reuse."""

from pathlib import Path
import subprocess
import sys
import threading
import time


def instrument(app):
    import bench
    import probe_edit
    report = probe_edit.instrument(app)
    original = subprocess.run
    records = []

    def probe(argv, *args, **kwargs):
        if "-recorder" not in argv:
            return original(argv, *args, **kwargs)
        folder = Path(kwargs["cwd"])
        job = Path(argv[-1]).stem
        aux = folder / (job + ".aux")
        before = bench.auxiliary_state(folder)
        point = dict(before=before, first_empty_aux_ms=None)
        records.append(point)
        done = threading.Event()

        def watch():
            while not done.wait(.01):
                try:
                    if aux.stat().st_size == 0:
                        point["first_empty_aux_ms"] = round(1000*(time.monotonic()-start), 3)
                        return
                except OSError:
                    continue

        start = time.monotonic()
        thread = threading.Thread(target=watch)
        thread.start()
        try:
            result = original(argv, *args, **kwargs)
        finally:
            point["process_ms"] = round(1000*(time.monotonic()-start), 3)
            done.set()
            thread.join()
        if result.returncode == 0:
            recorded = time.monotonic()
            inputs = bench.measurements.tex_inputs(folder, jobname=job, all_recorded=True)
            external = [f for f in inputs["files"] if f["scope"] != "project"]
            point.update(dependencies=len(external), dependency_digest=bench.measurements.digest(external))
            point["dependency_check_ms"] = round(1000*(time.monotonic()-recorded), 3)
            point["after"] = bench.auxiliary_state(folder)
            events = folder / (job + ".events")
            recorded = time.monotonic()
            point.update(events=app["digest"](events), event_bytes=events.stat().st_size)
            point["event_check_ms"] = round(1000*(time.monotonic()-recorded), 3)
        return result

    subprocess.run = probe

    def finish():
        data = report()
        data["ordinary_passes"] = records.copy()
        records.clear()
        return data
    return finish


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import trace_preview
    trace_preview.run(instrument)
