"""The script from end to end, against a stand-in for EDGAR: no network."""
import argparse
import csv
import os

import pytest

import link_8k
from conftest import USER_AGENT, cache_name

APPLE = [
    ("0000320193-19-000007", "8-K", "2019-01-29", "2.02,9.01", "2019-01-29T21:30:40.000Z"),
    ("0000320193-19-000003", "8-K", "2019-01-02", "2.02,7.01,9.01", "2019-01-02T21:33:17.000Z"),
    ("0000320193-18-000145", "10-K", "2018-11-05", "", "2018-11-05T13:01:40.000Z"),
]
MICROSOFT = [
    ("0001193125-19-021140", "8-K", "2019-01-30", "2.02,9.01", "2019-01-30T21:06:11.000Z"),
    ("0001193125-19-021999", "8-K", "2019-01-31", "5.07", "2019-01-31T22:10:00.000Z"),
]


def arguments(tmp_path, rows, **changes):
    source = tmp_path / "announcements.csv"
    source.write_text("\n".join(rows) + "\n", encoding="utf-8")
    held = dict(input=str(source), user_agent=USER_AGENT, out=str(tmp_path / "links.csv"), cache=str(tmp_path / "cache"))
    held.update(changes)
    return argparse.Namespace(**held)


def written(args):
    with open(args.out, newline="", encoding="utf-8") as lines:
        return list(csv.DictReader(lines))


def test_the_example_is_linked_and_the_other_columns_are_copied(site, tmp_path, capsys):
    site.add(320193, APPLE)
    site.add(789019, MICROSOFT)
    args = arguments(tmp_path, ["cik,date,note", "320193,2019-01-29,Apple fiscal Q1 2019", "789019,2019-01-30,Microsoft fiscal Q2 2019"])
    link_8k.run(args)
    apple, microsoft = written(args)
    assert list(apple) == ["cik", "date", "note"] + link_8k.OUT_COLS
    assert apple["note"] == "Apple fiscal Q1 2019"
    assert apple["status"] == "Item 2.02 8-K on the announcement day"
    assert (apple["accession"], apple["form"], apple["filing_date"], apple["items"]) == (
        "0000320193-19-000007", "8-K", "2019-01-29", "2.02,9.01",
    )  # fmt: skip
    assert (apple["days_to_filing"], apple["n_8k_same_day"]) == ("0", "1")
    # 21:30 UTC in January is 16:30 in New York.
    assert (apple["accepted_et"], apple["timing"]) == ("2019-01-29 16:30", "after market close")
    assert apple["url"] == "https://www.sec.gov/Archives/edgar/data/320193/000032019319000007/0000320193-19-000007-index.htm"
    assert (microsoft["accession"], microsoft["accepted_et"]) == ("0001193125-19-021140", "2019-01-30 16:06")
    out = capsys.readouterr().out.splitlines()
    assert out[0] == f"2 announcements written to {args.out}"
    assert out[1].split(None, 1) == ["2", "Item 2.02 8-K on the announcement day"]


def test_every_request_names_who_asks_and_a_second_run_asks_nothing(site, tmp_path):
    site.add(320193, APPLE)
    args = arguments(tmp_path, ["cik,date", "320193,2019-01-29", "0000320193,2019-01-03"])
    link_8k.run(args)
    assert [url for url, _ in site.asked] == ["https://data.sec.gov/submissions/CIK0000320193.json"]
    assert all(headers["User-agent"] == USER_AGENT for _, headers in site.asked)
    assert os.path.exists(os.path.join(args.cache, cache_name("https://data.sec.gov/submissions/CIK0000320193.json")))
    first = written(args)
    assert first[1]["status"] == "Item 2.02 8-K 1 to 2 days earlier" and first[1]["days_to_filing"] == "-1"
    site.asked.clear()
    link_8k.run(args)
    assert site.asked == [] and written(args) == first


def test_older_filings_are_read_from_the_files_the_list_names(site, tmp_path):
    older = {"name": "CIK0000320193-submissions-001.json", "filingCount": 1, "filingFrom": "2004-01-01", "filingTo": "2012-12-31"}
    far = {"name": "CIK0000320193-submissions-002.json", "filingCount": 1, "filingFrom": "1994-01-01", "filingTo": "2003-12-31"}
    site.add(320193, APPLE, files=[older, far])
    site.add_older(older["name"], [("0001193125-10-012085", "8-K", "2010-01-25", "2.02,9.01", "2010-01-25T21:31:00.000Z")])
    args = arguments(tmp_path, ["cik,date", "320193,2010-01-25", "320193,2019-01-29"])
    link_8k.run(args)
    then, later = written(args)
    assert (then["accession"], then["accepted_et"]) == ("0001193125-10-012085", "2010-01-25 16:31")
    assert later["accession"] == "0000320193-19-000007"
    # The file whose years lie outside the dates asked about is not requested.
    assert [url.rsplit("/", 1)[1] for url, _ in site.asked] == ["CIK0000320193.json", "CIK0000320193-submissions-001.json"]


def test_a_firm_edgar_does_not_know_and_a_date_without_a_filing_are_said_in_the_status(site, tmp_path, capsys):
    site.add(320193, APPLE)
    args = arguments(tmp_path, ["cik,date", "999999999,2019-01-29", "320193,2019-06-14"])
    link_8k.run(args)
    unknown, quiet = written(args)
    assert unknown["status"] == "CIK not found on EDGAR" and unknown["accession"] == ""
    assert quiet["status"] == "No 8-K within -2 to +6 days" and quiet["url"] == ""
    assert "CIK not found on EDGAR" in capsys.readouterr().out


def test_the_user_agent_and_the_columns_are_required(site, tmp_path):
    args = arguments(tmp_path, ["cik,date", "320193,2019-01-29"], user_agent="someone without an address")
    with pytest.raises(SystemExit) as stopped:
        link_8k.run(args)
    assert "--user-agent" in str(stopped.value)
    args = arguments(tmp_path, ["company,day", "320193,2019-01-29"])
    with pytest.raises(SystemExit) as stopped:
        link_8k.run(args)
    assert str(stopped.value) == "the input needs the columns cik and date"
    assert site.asked == []


@pytest.mark.parametrize(
    "row, said",
    [
        ("CIK0000320193,2019-01-29", "the cik 'CIK0000320193' is not a number (write 320193, not CIK0000320193)"),
        (",2019-01-29", "the cik '' is not a number"),
        ("320193,29/01/2019", "the date '29/01/2019' is not YYYY-MM-DD"),
        ("320193,", "the date '' is not YYYY-MM-DD"),
        ("320193", "the date None is not YYYY-MM-DD"),
    ],
)
def test_a_line_that_cannot_be_read_is_named_before_anything_is_asked(site, tmp_path, row, said):
    args = arguments(tmp_path, ["cik,date", "320193,2019-01-29", row])
    with pytest.raises(SystemExit) as stopped:
        link_8k.run(args)
    assert str(stopped.value).startswith(f"line 3 of {args.input}: ") and said in str(stopped.value)
    assert site.asked == [] and not os.path.exists(args.out)


def test_a_refusal_by_edgar_ends_in_one_line_after_five_attempts(site, tmp_path, monkeypatch):
    import urllib.error

    def refused(request, timeout=None):
        site.asked.append(request.full_url)
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", None, None)

    monkeypatch.setattr(link_8k.urllib.request, "urlopen", refused)
    args = arguments(tmp_path, ["cik,date", "320193,2019-01-29"])
    with pytest.raises(SystemExit) as stopped:
        link_8k.run(args)
    assert str(stopped.value).startswith("could not retrieve https://data.sec.gov/submissions/CIK0000320193.json after five attempts.")
    assert "check --user-agent" in str(stopped.value)
    assert len(site.asked) == 5
