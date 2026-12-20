# SPDX-License-Identifier: GPL-2.0-or-later
"""Lock cost-sensitive workflow choices and the review-only evidence parser."""

import json
from pathlib import Path
import re
import unittest

from tools import runner_policy

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {"ubuntu-24.04", "macos-15", "windows-2025", "ubuntu-24.04-arm",
           "macos-15-intel", "windows-11-arm", "macos-26"}
GUARD = ("github.repository == 'frangled123/novatex-engine' && github.event.repository.id == 1494887121 "
         "&& github.event.repository.visibility == 'public' && github.event.repository.private == false")


class HostedPolicy(unittest.TestCase):
    def test_every_job_checks_identity_public_visibility_and_label(self):
        files = sorted((ROOT / ".github/workflows").glob("*.y*ml"))
        self.assertTrue(files)
        labels = set()
        for file in files:
            text = file.read_text()
            self.assertIn("\npermissions:\n  contents: read\n", text)
            self.assertIn("\n  cancel-in-progress: true\n", text)
            self.assertNotRegex(text, r"(?im): write *$|upload-artifact|actions/cache|secrets\.")
            jobs = re.split(r"(?m)^  [\w-]+:\n", text.split("\njobs:\n", 1)[1])[1:]
            self.assertTrue(jobs)
            names = re.findall(r"(?m)^  ([\w-]+):\n", text.split("\njobs:\n", 1)[1])
            for name, job in zip(names, jobs, strict=True):
                gate = file.name == "reference.yml" and name == "pdf"
                expected = ("always() && " if gate else "") + GUARD
                self.assertEqual(re.findall(r"(?m)^    if: (.*)$", job), [expected])
                self.assertRegex(job, r"(?m)^    timeout-minutes: \d+$")
                target, = re.findall(r"(?m)^    runs-on: (.*)$", job)
                if target == "${{ matrix.label }}":
                    self.assertIn("max-parallel: 2", job)
                    expr, = re.findall(r"(?m)^        label: (.*)$", job)
                    match = re.fullmatch(
                        r"\$\{\{ fromJSON\(needs.scope.outputs.expand == 'true' && '([^']+)'"
                        r" \|\| '([^']+)'\) \}\}", expr)
                    self.assertIsNotNone(match)
                    expanded, core = map(json.loads, match.groups())
                    self.assertEqual(core, ["macos-15", "windows-2025"])
                    self.assertTrue(set(core) <= set(expanded))
                    self.assertEqual(len(expanded), len(set(expanded)))
                    labels.update(expanded)
                else:
                    self.assertEqual(target, "ubuntu-24.04")
                    labels.add(target)
                for action in re.findall(r"(?m)^ +(?:- )?uses: (\S+)", job):
                    self.assertRegex(action, r"^actions/checkout@[0-9a-f]{40}$")
                self.assertEqual(job.count("actions/checkout@"), job.count("persist-credentials: false"))
        self.assertEqual(labels, ALLOWED)

    def test_pdf_requires_native_experiments_and_browser_even_after_failure(self):
        text = (ROOT / ".github/workflows/reference.yml").read_text()
        jobs = dict(re.findall(r"(?ms)^  ([\w-]+):\n(.*?)(?=^  [\w-]+:|\Z)", text.split("\njobs:\n", 1)[1]))
        self.assertEqual(set(jobs), {"native", "experiments", "browser", "pdf"})
        self.assertIn("tools/check_rolling.py", jobs["native"])
        self.assertIn("tools/check_canopy.py", jobs["experiments"])
        self.assertIn("tools/check_wasm.py", jobs["browser"])
        self.assertIn("tools/bench_workers.py", jobs["browser"])
        gate = jobs["pdf"]
        self.assertIn("    needs: [native, experiments, browser]\n", gate)
        self.assertNotIn("continue-on-error", text)
        for job in ("native", "experiments", "browser"):
            # The first LuaLaTeX invocation populates the job-private font cache.
            # Every subsequent read-order comparison needs a primed pair.
            job_text = jobs[job]
            self.assertLess(job_text.index("tools/build_twins.py"), job_text.index("tools/check_twins.py"))
            for probe in ("tools/check_tokens.py", "tools/check_wasm.py"):
                if probe in job_text:
                    self.assertLess(job_text.index("tools/check_twins.py"), job_text.index(probe))
            self.assertIn(job.upper()+": ${{ needs."+job+".result }}", gate)
        self.assertTrue(gate.strip().endswith(
            'test "$NATIVE" = success && test "$EXPERIMENTS" = success && test "$BROWSER" = success'))

    def test_excerpts_do_not_evaluate_embedded_script_or_follow_off_site_redirects(self):
        reader = runner_policy.Excerpts()
        reader.feed("<h2>Public repositories</h2><script>larger runners</script>"
                    "<tr><td>Linux</td><td><code>ubuntu-24.04</code></td></tr>")
        self.assertEqual(reader.lines, ["Public repositories", "Linux ubuntu-24.04"])
        for url in ("http://docs.github.com/article", "https://docs.github.com.example.org/"):
            with self.assertRaises(ValueError):
                runner_policy.DocsOnly().redirect_request(None, None, None, None, None, url)
