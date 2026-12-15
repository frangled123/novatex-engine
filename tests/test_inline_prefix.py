# SPDX-License-Identifier: GPL-2.0-or-later
"""Reject ambiguous boundaries, stale engine files, wrong replies and accidental publication."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from tools import (bench_prefix as bp, check_inline, novatex_cli as cli, novatex_prefix as prefix,
                   novatex_state as state)


class Prefix(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()

    def test_boundary_is_a_physical_line_and_a_byte_count(self):
        start = "% 可用\r\n\\begin{document}\r\n".encode()
        self.assertEqual(prefix.boundary(start + b"body"), start)
        for extra in (b"%", b" ", br"\begin{document}", b"\r"):
            self.assertIsNone(prefix.boundary(extra + start.split(b"\n", 1)[1]))
        for end in (b"suffix\n", b"%\n", b"", b"\r"):
            self.assertIsNone(prefix.boundary(br"\begin{document}" + end))

    def test_no_entry_name_or_sample_whitelist(self):
        root = self.base / "paper"
        entry = root / "江岸.tex"
        for case in ("grid", "echo"):
            files = bp.revision(case, 3, 5)
            bp.st.stage(root, files, entry.name)
            self.assertTrue(state.admitted(root, entry, cli.snapshot(root, entry.stem))[0][0])
            self.assertTrue(prefix.boundary(entry.read_bytes()))
            for bad in (br"\directlua{}", br"\write18{}", br"\input{../out.tex}", br"^^5c"):
                entry.write_bytes(files["main.tex"].replace(br"\section", bad + br"\section"))
                self.assertFalse(state.admitted(root, entry, cli.snapshot(root, entry.stem)))

    def test_matched_install_rejects_each_substituted_file_with_original_timestamp(self):
        root = self.base
        (root / "bin").mkdir()
        (root / "formats").mkdir()
        files = [root / "bin/novatex", root / "bin/candidate-lualatex", root / "formats/lualatex.fmt"]
        for p in files:
            p.write_bytes(b"test")
        sha = state.sha(files[0])
        twins = root / "build.json"
        twins.write_text(json.dumps(dict(upstream={}, format_sha256=sha)))
        settings = dict.fromkeys(prefix.SETTINGS, str(root / "formats"))
        record = root / "session.json"
        record.write_text(json.dumps(dict(upstream={}, baseline_sha256=state.sha(twins),
                          binary=dict(sha256=sha), launchers=dict(candidate=sha),
                          inline=dict(settings=settings, protocol=1))))
        installation = prefix.Installation(root)
        for p in [*files, twins, record]:
            data, stamp = p.read_bytes(), p.stat()
            p.write_bytes(b"x" + data[1:])
            os.utime(p, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            with self.assertRaises(RuntimeError):
                installation.check()
            p.write_bytes(data)
            installation.check()

    def test_unavailable_and_non_linux_do_not_start_a_worker(self):
        with patch.object(prefix.sys, "platform", "linux"):
            self.assertEqual(prefix.open_engine(self.base), (None, "session-unavailable"))
        for name in ("win32", "darwin"):
            with patch.object(prefix.sys, "platform", name), patch.object(prefix, "Installation") as build:
                self.assertEqual(prefix.open_engine(self.base), (None, "linux-only"))
                build.assert_not_called()

    def test_no_replay_when_the_consumed_aux_changes(self):
        item = prefix.Worker(self.base, Path("x.tex"), b"p")
        (self.base / "x.aux").write_bytes(b"mutated")
        with self.assertRaisesRegex(prefix.Retire, "aux-changed"):
            item.run([], {}, lambda: None, {}, {"x.aux": "old"})
        self.assertIsNone(item.process)

    def test_malformed_or_out_of_order_response_is_not_a_result(self):
        item = prefix.Worker(self.base, Path("x.tex"), b"p")
        for line in (b"NV6 ready 123 4", b"NV6 done 123", b"NV6 done -2 4", b"NV6 fallback fork"):
            item.pending = b"\n" + line + b"\n"
            with self.assertRaises(prefix.Retire):
                item.receive(b"done", lambda: None)

    @unittest.skipUnless(sys.platform == "linux", "Linux engine pipes")
    def test_deadline_and_cancellation_reap_a_silent_engine(self):
        for failure in ("cancelled", "deadline"):
            marker = self.base / "stop"
            deadline = time.monotonic() + .1
            marker.unlink(missing_ok=True)
            if failure == "cancelled":
                marker.touch()
            item = prefix.Worker(self.base, Path("x.tex"), b"p")
            item.process = proc = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(10)"],
                start_new_session=True, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                with self.assertRaisesRegex(RuntimeError, failure):
                    item.receive(b"ready", lambda: cli.check_request(deadline, marker))
            finally:
                item.close()
                item.close()
            self.assertIsNotNone(proc.returncode)

    def test_distinct_real_revisions_balanced_rotation_and_paid_preparation(self):
        for case in ("echo", "grid"):
            history = list(bp.history(case, 30))
            unique = set()
            for i, (label, files) in enumerate(history):
                if label not in ("main", "external"):
                    continue
                previous = history[i-1][1]
                changed = [p for p, v in files.items() if v != previous[p]]
                self.assertEqual(len(changed), 1)
                self.assertEqual(changed[0] == "main.tex", label == "main")
                unique.add(bp.daily.bench_edits.identify(files)["revision"])
            self.assertEqual(len(unique), 60)
        for pos in range(5):
            self.assertEqual(set(bp.rotate(i)[pos] for i in range(5)), set(bp.MODES))
        report = dict(exit_ms={"current": 2}, rows=[])
        for i, charge in enumerate((15, 6, 6)):
            builds = {k: dict(ms=10) for k in bp.MODES}
            builds["current"] = dict(ms=charge, engine_session=dict(decision="prepare" if not i else "hit"))
            report["rows"].append(dict(label="main" if i else "first", builds=builds))
        bp.summarize(report)
        self.assertEqual(report["break_even"]["retained"]["sustained_after_edits"], 2)
        self.assertIsNone(report["groups"]["main"]["retained_over_current"])

    def test_fault_sequence_checks_cold_outputs_before_rearming(self):
        pdf = self.base / "preview.pdf"
        pdf.write_bytes(b"good")
        def step(mode, reason, calls=2):
            return dict(status="unverified", revision="same", decision="cold", reason=reason, output=pdf.name,
                        sha256=state.sha(pdf), calls=[{}]*calls, engine_session=dict(decision=mode))
        rows = [step("fallback", "setup-cooldown") for _ in range(3)]
        rows += [step("prepare", "cold"), step("result", "", 0)]
        proof = dict(glyphs=["good"], pages=[])
        with patch.object(bp.daily, "check_pdf", return_value=proof) as read:
            seq, last = check_inline.settle(lambda i: rows[i-1], 0, rows[0], proof, self.base)
            self.assertEqual((seq, last, read.call_count), (5, rows[3], 4))
        with patch.object(bp.daily, "check_pdf", return_value=dict(proof, glyphs=["stale"])):
            with self.assertRaisesRegex(RuntimeError, "Wrong complete PDF"):
                check_inline.settle(lambda i: rows[i-1], 0, rows[0], proof, self.base)
