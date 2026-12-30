"""A stand-in for EDGAR: filing lists in the shape of data.sec.gov/submissions, served without a network."""
import hashlib
import json
import os
import sys
import urllib.error

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import link_8k  # noqa: E402

USER_AGENT = "Test Runner test@example.com"


def submissions(rows, files=()):
    """The body of CIK##########.json for ``rows`` of (accession, form, filing date, items, acceptance stamp)."""
    return {"cik": "1", "filings": {"recent": columns(rows), "files": list(files)}}


def columns(rows):
    names = ("accessionNumber", "form", "filingDate", "items", "acceptanceDateTime")
    return {name: [row[index] for row in rows] for index, name in enumerate(names)}


class Site:
    """What EDGAR would answer: ``pages`` maps an address to a JSON document; anything else is a 404."""

    def __init__(self):
        self.pages = {}
        self.asked = []

    def add(self, cik, rows, files=()):
        self.pages[f"{link_8k.SUB}CIK{int(cik):010d}.json"] = submissions(rows, files)

    def add_older(self, name, rows):
        self.pages[link_8k.SUB + name] = columns(rows)

    def urlopen(self, request, timeout=None):
        self.asked.append((request.full_url, dict(request.header_items())))
        if request.full_url not in self.pages:
            raise urllib.error.HTTPError(request.full_url, 404, "Not Found", None, None)
        body = json.dumps(self.pages[request.full_url]).encode()

        class Answer:
            def read(self):
                return body

        return Answer()


@pytest.fixture
def site(monkeypatch):
    stand_in = Site()
    monkeypatch.setattr(link_8k.urllib.request, "urlopen", stand_in.urlopen)
    # No waiting between requests or after a refusal in the tests.
    monkeypatch.setattr(link_8k.time, "sleep", lambda seconds: None)
    return stand_in


def cache_name(url):
    return hashlib.sha1(url.encode()).hexdigest()
