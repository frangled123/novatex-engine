#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Collect public GitHub Docs evidence for human review. Never run fetched text."""

from hashlib import sha256
from html.parser import HTMLParser
import re
import urllib.parse
import urllib.request

RUNNERS = "https://docs.github.com/en/actions/reference/runners/github-hosted-runners"
BILLING = "https://docs.github.com/en/billing/concepts/product-billing/github-actions"
INTEREST = re.compile(r"public repositor|standard runner|free|larger runners?|"
                      r"\b(?:ubuntu|windows|macos)-[0-9]", re.I)


class DocsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urlsplit(newurl)
        if (target.scheme, target.netloc) != ("https", "docs.github.com"):
            raise ValueError("Unexpected GitHub Docs redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Excerpts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []
        self.lines = []
        self.ignore = False

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.ignore = True
        elif tag in {"br", "th", "td"}:
            self.text.append(" ")
        elif tag in {"tr", "p", "li", "h1", "h2", "h3", "h4"}:
            self.flush()

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.ignore = False
        elif tag in {"tr", "p", "li", "h1", "h2", "h3", "h4"}:
            self.flush()

    def handle_data(self, data):
        if not self.ignore:
            self.text.append(data)

    def flush(self):
        value = " ".join("".join(self.text).split())
        if INTEREST.search(value):
            self.lines.append(value)
        self.text.clear()


def review(url):
    with urllib.request.build_opener(DocsOnly).open(url, timeout=20) as reply:
        content = reply.read(4 * 1024 * 1024 + 1)
        if len(content) > 4 * 1024 * 1024 or reply.headers.get_content_type() != "text/html":
            raise ValueError("Unexpected GitHub Docs article")
        print("Source", reply.url, "SHA-256", sha256(content).hexdigest())
    parser = Excerpts()
    parser.feed(content.decode("utf-8"))
    parser.close()
    parser.flush()
    if not parser.lines:
        raise ValueError("No billing or runner excerpts")
    for line in parser.lines[:70]:
        # Never emit a workflow command, even if an article contains an example.
        print("GitHub Docs |", line[:1300].replace("##[", "# #["))


if __name__ == "__main__":
    for article in (RUNNERS, BILLING):
        try:
            review(article)
        except (OSError, ValueError) as error:
            # Existing Ubuntu checks can proceed. Adding a label still needs review.
            print("Free eligibility unconfirmed. Do not add runner labels.", article, type(error).__name__)
