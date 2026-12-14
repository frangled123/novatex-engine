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
            for job in jobs:
                self.assertEqual(re.findall(r"(?m)^    if: (.*)$", job), [GUARD])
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

    def test_excerpts_do_not_evaluate_embedded_script_or_follow_off_site_redirects(self):
        reader = runner_policy.Excerpts()
        reader.feed("<h2>Public repositories</h2><script>larger runners</script>"
                    "<tr><td>Linux</td><td><code>ubuntu-24.04</code></td></tr>")
        self.assertEqual(reader.lines, ["Public repositories", "Linux ubuntu-24.04"])
        for url in ("http://docs.github.com/article", "https://docs.github.com.example.org/"):
            with self.assertRaises(ValueError):
                runner_policy.DocsOnly().redirect_request(None, None, None, None, None, url)
