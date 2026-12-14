# SPDX-License-Identifier: GPL-2.0-or-later
"""Reject stale bindings, incomplete traces, and changed error locations."""

import unittest

from tools import bench_experiment, check_tokens as tokens


class TokenControls(unittest.TestCase):
    def test_trace_needs_scanner_events_and_correct_expansion_order(self):
        trace = "\n".join(["NVT9-OPEN", r"\labeltext #1->", r"\pair #1/#2", "#1<-!",
                           "!->reed", r"\site ->B", *tokens.EXPECTED, "NVT9-CLOSE", ""])
        tokens.expansion(trace)
        for bad in (trace + trace, trace.replace("#1<-!", ""), trace.replace("BBB", "AAA"),
                    trace.replace("east/inner", "inner/inner"), trace.replace("outer|!", "outer|reed")):
            with self.assertRaises(RuntimeError):
                tokens.expansion(bad)

    def test_error_requires_both_contexts_and_exact_source_line(self):
        source = (tokens.FIXTURE / "error.tex").read_bytes()
        log = r"""./main.tex:9: Undefined control sequence.
\inspect #1->\ifnum #1=2 \MissingSurveyCommand
                                               \fi
\dispatch #1->\inspect {#1}
                           \relax
l.9 \dispatch{2}
"""
        tokens.context(log, source)
        for bad in (log.replace("l.9", "l.8"), log.replace(":9:", ":8:"),
                    log.replace(r"\dispatch #1", r"\notdispatch #1"),
                    log.replace("MissingSurveyCommand", "WrongCommand")):
            with self.assertRaises(RuntimeError):
                tokens.context(bad, source)

    def test_must_observe_reuse_and_linked_path(self):
        def check(data):
            row = dict(passes=1, processes=[dict(tool="engine", experiments=[data])])
            bench_experiment.check_sample("tokens", row, True)
        check("NOVATEX_TOKENS_V1 10 20 30 0")
        for marker in ("NOVATEX_TOKENS_V1 0 20 30 0", "NOVATEX_TOKENS_V1 1 2 3",
                       "NOVATEX_TOKENS_V1 10 20 0 1", "NOVATEX_FORMAT_V1 10 20 30 1"):
            with self.assertRaises(RuntimeError):
                check(marker)

    def test_direct_reads_must_keep_the_scanner_fallback(self):
        def check(records, enabled=True):
            proc = dict(tool="engine", experiments=records)
            bench_experiment.check_sample("dispatch", dict(passes=1, processes=[proc]), enabled)
        marker = "NOVATEX_DISPATCH_V1 7 4 3 1 0"
        check([marker])
        check([], False)
        for data in [[], [marker, marker], ["NOVATEX_TOKENS_V1 7 4 3 1"],
                     ["NOVATEX_DISPATCH_V1 0 4 3 1 0"], ["NOVATEX_DISPATCH_V1 7 0 3 1 0"],
                     ["NOVATEX_DISPATCH_V1 7 4 3 0 0"], ["NOVATEX_DISPATCH_V1 7 4 3 1 -1"]]:
            with self.assertRaises(RuntimeError):
                check(data)
        with self.assertRaises(RuntimeError):
            check([marker], False)
