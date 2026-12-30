"""The selection rules and the clock, on filings written by hand."""
from datetime import date

import pytest

import link_8k


def filing(accession, form, day, items, accepted):
    return {"accession": accession, "form": form, "filing_date": day, "date": date.fromisoformat(day), "items": items,
            "accepted": accepted, "i202": "2.02" in items}  # fmt: skip


def test_an_item_202_filing_up_to_six_days_later_wins_over_another_8k_on_the_day():
    filings = [
        filing("a", "8-K", "2015-10-29", "7.01,9.01", "2015-10-29T12:30:00.000Z"),
        filing("b", "8-K", "2015-11-04", "2.02,9.01", "2015-11-04T15:00:00.000Z"),
    ]
    record = link_8k.link(filings, 1, date(2015, 10, 29))
    assert (record["accession"], record["days_to_filing"], record["status"]) == ("b", 6, "Item 2.02 8-K 2 to 6 days later")
    # Seven days later is outside the window: the 8-K of the day is taken, and flagged.
    record = link_8k.link(filings, 1, date(2015, 10, 28))
    assert (record["accession"], record["days_to_filing"], record["status"]) == ("a", 1, "8-K at the date without item 2.02")


def test_a_later_day_is_tried_before_an_earlier_one():
    filings = [
        filing("early", "8-K", "2020-02-03", "2.02", "2020-02-03T21:05:00.000Z"),
        filing("late", "8-K", "2020-02-07", "2.02", "2020-02-07T21:05:00.000Z"),
    ]
    assert link_8k.link(filings, 1, date(2020, 2, 4))["accession"] == "late"
    assert link_8k.link(filings[:1], 1, date(2020, 2, 5))["accession"] == "early"
    assert link_8k.link(filings[:1], 1, date(2020, 2, 6))["status"] == "No 8-K within -2 to +6 days"


def test_an_amendment_is_taken_only_when_no_original_has_the_item():
    filings = [
        filing("amended", "8-K/A", "2021-05-04", "2.02,9.01", "2021-05-04T12:00:00.000Z"),
        filing("original", "8-K", "2021-05-06", "2.02,9.01", "2021-05-06T12:00:00.000Z"),
    ]
    assert link_8k.link(filings, 1, date(2021, 5, 4))["accession"] == "original"
    assert link_8k.link(filings[:1], 1, date(2021, 5, 4))["form"] == "8-K/A"


def test_of_two_filings_on_the_day_the_one_accepted_first_is_taken_and_both_are_counted():
    filings = sorted(
        [
            filing("second", "8-K", "2022-07-26", "2.02,9.01", "2022-07-26T20:30:00.000Z"),
            filing("first", "8-K", "2022-07-26", "2.02", "2022-07-26T20:05:00.000Z"),
        ],
        key=lambda held: held["accepted"],
    )
    record = link_8k.link(filings, 1, date(2022, 7, 26))
    assert (record["accession"], record["n_8k_same_day"]) == ("first", 2)


@pytest.mark.parametrize(
    "stamp, local, flag",
    [
        ("2015-04-30T20:05:00.000Z", "2015-04-30 16:05", "after market close"),  # daylight time: UTC-4
        ("2015-11-02T15:00:00.000Z", "2015-11-02 10:00", "during market hours"),  # standard time: UTC-5
        ("2019-01-29T14:29:59.000Z", "2019-01-29 09:29", "before market open"),
        ("2019-01-29T14:30:00.000Z", "2019-01-29 09:30", "during market hours"),
        ("2019-01-29T20:59:00.000Z", "2019-01-29 15:59", "during market hours"),
        ("2019-01-29T21:00:00.000Z", "2019-01-29 16:00", "after market close"),
        ("2019-07-30T02:10:00.000Z", "2019-07-29 22:10", "after market close"),  # the New York day is the day before
        ("2021-03-14T06:59:00.000Z", "2021-03-14 01:59", "before market open"),  # the hour before clocks go forward
        ("2021-03-14T07:00:00.000Z", "2021-03-14 03:00", "before market open"),
        ("2021-11-07T05:59:00.000Z", "2021-11-07 01:59", "before market open"),  # the hour before clocks go back
        ("2021-11-07T06:00:00.000Z", "2021-11-07 01:00", "before market open"),
        ("2006-04-03T13:00:00.000Z", "2006-04-03 09:00", "before market open"),  # before 2007 daylight time began in April
        ("2006-03-20T13:00:00.000Z", "2006-03-20 08:00", "before market open"),
    ],
)
def test_an_acceptance_stamp_becomes_new_york_time(stamp, local, flag):
    assert link_8k.timing_of(stamp) == (local, flag)


def test_a_stamp_without_a_zone_is_read_as_utc_and_a_missing_one_gives_nothing():
    assert link_8k.timing_of("2019-01-29T21:30:40") == ("2019-01-29 16:30", "after market close")
    assert link_8k.timing_of("") == ("", "")


def test_the_filings_of_the_day_are_counted_the_same_way_with_and_without_item_202():
    # An 8-K and an amendment on one day, neither with item 2.02: both are filings of that day.
    filings = [
        filing("plain", "8-K", "2023-08-01", "7.01", "2023-08-01T12:00:00.000Z"),
        filing("amendment", "8-K/A", "2023-08-01", "9.01", "2023-08-01T13:00:00.000Z"),
    ]
    record = link_8k.link(filings, 1, date(2023, 8, 1))
    assert (record["accession"], record["status"], record["n_8k_same_day"]) == ("plain", "8-K at the date without item 2.02", 2)
    with_item = [filing("plain", "8-K", "2023-08-01", "2.02", "2023-08-01T12:00:00.000Z"), filings[1]]
    assert link_8k.link(with_item, 1, date(2023, 8, 1))["n_8k_same_day"] == 2


# Without a time-zone database (Windows without the tzdata package) the script applies the rules itself.


def test_without_a_zone_database_the_stamps_convert_the_same(monkeypatch):
    monkeypatch.setattr(link_8k, "NEW_YORK", None)
    assert link_8k.timing_of("2015-04-30T20:05:00.000Z") == ("2015-04-30 16:05", "after market close")
    assert link_8k.timing_of("2015-11-02T15:00:00.000Z") == ("2015-11-02 10:00", "during market hours")
    assert link_8k.timing_of("2021-03-14T06:59:00.000Z")[0] == "2021-03-14 01:59"
    assert link_8k.timing_of("2021-03-14T07:00:00.000Z")[0] == "2021-03-14 03:00"
    assert link_8k.timing_of("2021-11-07T05:59:00.000Z")[0] == "2021-11-07 01:59"
    assert link_8k.timing_of("2021-11-07T06:00:00.000Z")[0] == "2021-11-07 01:00"
    assert link_8k.timing_of("2006-04-03T13:00:00.000Z")[0] == "2006-04-03 09:00"
    assert link_8k.timing_of("2006-03-20T13:00:00.000Z")[0] == "2006-03-20 08:00"
    assert link_8k.timing_of("2006-10-29T05:59:00.000Z")[0] == "2006-10-29 01:59"
    assert link_8k.timing_of("2006-10-29T06:00:00.000Z")[0] == "2006-10-29 01:00"


def test_the_rules_agree_with_the_zone_database_for_every_hour_since_edgar_went_electronic(monkeypatch):
    from datetime import datetime, timedelta, timezone

    zoneinfo = pytest.importorskip("zoneinfo")
    try:
        database = zoneinfo.ZoneInfo("America/New_York")
    except Exception:
        pytest.skip("no time-zone database on this machine")
    monkeypatch.setattr(link_8k, "NEW_YORK", None)
    moment, end, step = datetime(1993, 1, 1, tzinfo=timezone.utc), datetime(2031, 1, 1, tzinfo=timezone.utc), timedelta(hours=1)
    while moment < end:
        by_rule, by_database = link_8k.new_york_time(moment), moment.astimezone(database)
        assert (by_rule.year, by_rule.month, by_rule.day, by_rule.hour) == (
            by_database.year, by_database.month, by_database.day, by_database.hour,
        ), moment  # fmt: skip
        moment += step
