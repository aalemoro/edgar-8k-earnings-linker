#!/usr/bin/env python3
"""
Link earnings-announcement dates to the 8-K filing that carries the press release (SEC EDGAR).

For every row of an input CSV (a CIK and an announcement date) the script looks at the firm's 8-K
filings from two days before to six days after the date and picks the one that reports
"Item 2.02 Results of Operations and Financial Condition". It writes the accession number, the
items, the acceptance time in New York time, a before-open / during-hours / after-close flag and
the URL of the filing index.

Usage
  python link_8k.py --input announcements.csv --user-agent "Your Name your.email@university.edu" \
      --out links.csv
  python link_8k.py --selftest            # logic only, no network

Input   CSV with the columns cik and date (YYYY-MM-DD); any other column is copied to the output.
Output  the input columns plus status, accession, form, filing_date, days_to_filing, items,
        accepted_et, timing, n_8k_same_day, url.

Notes
  * The SEC asks automated clients to identify themselves in the User-Agent (name and email) and
    to stay under 10 requests per second. The script waits 0.15 s between requests.
  * Filing lists come from https://data.sec.gov/submissions/ and are cached in --cache.
  * Only the Python standard library is used (Python 3.9 or newer).
"""
import argparse, csv, hashlib, json, os, sys, time, urllib.error, urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

SUB = "https://data.sec.gov/submissions/"
try:
    NEW_YORK = ZoneInfo("America/New_York")
except Exception:      # Windows has no time-zone database of its own: without the tzdata package, use the rules below
    NEW_YORK = None
WINDOW = (-2, 6)                               # days relative to the announcement date
LAGS = (0, 1, 2, 3, 4, 5, 6, -1, -2)           # order in which the days are tried
OUT_COLS = ["status", "accession", "form", "filing_date", "days_to_filing", "items", "accepted_et",
            "timing", "n_8k_same_day", "url"]


class Edgar:
    """Small polite client: declared User-Agent, pause between requests, retries, disk cache."""

    def __init__(self, user_agent, cache="edgar_cache", pause=0.15):
        self.ua, self.cache, self.pause, self.last, self.requests = user_agent, cache, pause, 0.0, 0
        os.makedirs(cache, exist_ok=True)

    def get(self, url):
        path = os.path.join(self.cache, hashlib.sha1(url.encode()).hexdigest())
        if os.path.exists(path):
            with open(path, "rb") as f:
                return f.read()
        for attempt in range(5):
            wait = self.last + self.pause - time.time()
            if wait > 0:
                time.sleep(wait)
            self.last = time.time()
            self.requests += 1
            try:
                req = urllib.request.Request(url, headers={"User-Agent": self.ua, "Accept-Encoding": "identity"})
                body = urllib.request.urlopen(req, timeout=120).read()
                with open(path, "wb") as f:
                    f.write(body)
                return body
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                time.sleep(15 if e.code in (403, 429) else 3 * (attempt + 1))
            except Exception:
                time.sleep(3 * (attempt + 1))
        raise RuntimeError("could not retrieve " + url)


def _nth_sunday(year, month, n):
    """The n-th Sunday of a month; n = -1 is the last one."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))
    last = date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() + 1) % 7)


def new_york_time(t):
    """A time with a zone as New York wall-clock time.

    With a time-zone database this is the database's answer. Without one (Windows, unless the tzdata
    package is installed) it follows the United States rules in force since 1987, which covers every
    electronic filing on EDGAR: daylight time from the second Sunday of March to the first Sunday of
    November since 2007, from the first Sunday of April to the last Sunday of October before, changing
    at 2:00 local time."""
    if NEW_YORK is not None:
        return t.astimezone(NEW_YORK)
    t = t.astimezone(timezone.utc)
    begins, ends = ((3, 2), (11, 1)) if t.year >= 2007 else ((4, 1), (10, -1))
    start = datetime.combine(_nth_sunday(t.year, *begins), datetime.min.time(), timezone.utc) + timedelta(hours=7)
    end = datetime.combine(_nth_sunday(t.year, *ends), datetime.min.time(), timezone.utc) + timedelta(hours=6)
    return t + timedelta(hours=-4 if start <= t < end else -5)


def timing_of(accepted):
    """Acceptance stamp of the submissions API (UTC) -> ('YYYY-MM-DD HH:MM' New York time, flag)."""
    if not accepted:
        return "", ""
    t = datetime.fromisoformat(accepted.replace("Z", "+00:00"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    et = new_york_time(t)
    minutes = et.hour * 60 + et.minute
    flag = "before market open" if minutes < 570 else "during market hours" if minutes < 960 else "after market close"
    return et.strftime("%Y-%m-%d %H:%M"), flag


def filings_8k(ed, cik, lo, hi):
    """8-K and 8-K/A filings of a CIK with filing date between lo and hi, oldest acceptance first.
    Returns None when EDGAR has no such CIK."""
    body = ed.get(f"{SUB}CIK{int(cik):010d}.json")
    if body is None:
        return None
    j, rows = json.loads(body), {}

    def take(a):
        for acc, form, fd, items, acpt in zip(a["accessionNumber"], a["form"], a["filingDate"], a["items"],
                                               a["acceptanceDateTime"]):
            if form in ("8-K", "8-K/A") and lo <= fd <= hi:
                rows[acc] = {"accession": acc, "form": form, "filing_date": fd, "date": date.fromisoformat(fd),
                             "items": items, "accepted": acpt, "i202": "2.02" in items}

    take(j["filings"]["recent"])
    for f in j["filings"].get("files", []):
        if f["filingTo"] >= lo and f["filingFrom"] <= hi:
            older = ed.get(SUB + f["name"])
            if older is not None:
                take(json.loads(older))
    return sorted(rows.values(), key=lambda r: r["accepted"])


def choose(filings, day):
    """Pick the filing for an announcement day.
    Returns (days_to_filing, filing, number of 8-Ks on that day, has_item_202) or None.
    Order: an 8-K with item 2.02 on the day, the next day, 2 to 6 days later, 1 to 2 days earlier;
    then an 8-K/A with item 2.02 in the same order; then any 8-K on the day or the next day."""
    near = [((f["date"] - day).days, f) for f in filings if WINDOW[0] <= (f["date"] - day).days <= WINDOW[1]]
    for form in ("8-K", "8-K/A"):
        for lag in LAGS:
            s = [f for l, f in near if l == lag and f["i202"] and f["form"] == form]
            if s:
                return lag, s[0], sum(1 for l, f in near if l == lag), True
    for lag in (0, 1):
        s = [f for l, f in near if l == lag and f["form"] == "8-K"]
        if s:
            return lag, s[0], sum(1 for l, f in near if l == lag), False
    return None


def status_of(lag, has_202):
    if not has_202:
        return "8-K at the date without item 2.02"
    if lag == 0:
        return "Item 2.02 8-K on the announcement day"
    if lag == 1:
        return "Item 2.02 8-K the next day"
    return "Item 2.02 8-K 2 to 6 days later" if lag > 1 else "Item 2.02 8-K 1 to 2 days earlier"


def link(filings, cik, day):
    """One output record (dict with OUT_COLS) for a CIK's filings and an announcement day."""
    out = dict.fromkeys(OUT_COLS, "")
    if filings is None:
        out["status"] = "CIK not found on EDGAR"
        return out
    res = choose(filings, day)
    if res is None:
        out["status"] = f"No 8-K within {WINDOW[0]} to +{WINDOW[1]} days"
        return out
    lag, f, n_day, has_202 = res
    accepted_et, flag = timing_of(f["accepted"])
    acc = f["accession"]
    out.update(status=status_of(lag, has_202), accession=acc, form=f["form"], filing_date=f["filing_date"],
               days_to_filing=lag, items=f["items"], accepted_et=accepted_et, timing=flag, n_8k_same_day=n_day,
               url=f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{acc}-index.htm")
    return out


def run(args):
    if not args.user_agent or "@" not in args.user_agent:
        sys.exit('--user-agent "Your Name your.email@university.edu" is required (the SEC asks for it)')
    with open(args.input, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows or "cik" not in rows[0] or "date" not in rows[0]:
        sys.exit("the input needs the columns cik and date")
    days = []
    for line, r in enumerate(rows, 2):
        try:
            days.append(date.fromisoformat((r["date"] or "")[:10]))
        except ValueError:
            sys.exit(f"line {line} of {args.input}: the date {r['date']!r} is not YYYY-MM-DD")
        try:
            int(r["cik"])
        except (TypeError, ValueError):
            sys.exit(f"line {line} of {args.input}: the cik {r['cik']!r} is not a number (write 320193, not CIK0000320193)")
    lo = (min(days) + timedelta(days=WINDOW[0] - 5)).isoformat()
    hi = (max(days) + timedelta(days=WINDOW[1] + 5)).isoformat()
    ed, by_cik = Edgar(args.user_agent, args.cache), {}
    for n, cik in enumerate(sorted({int(r["cik"]) for r in rows}), 1):
        try:
            by_cik[cik] = filings_8k(ed, cik, lo, hi)
        except RuntimeError as error:
            sys.exit(f"{error} after five attempts. EDGAR refuses clients that do not identify themselves or that ask "
                     "too fast: check --user-agent and try again later; what was read so far is in the cache")
        if n % 100 == 0:
            print(n, "firms read,", ed.requests, "requests", file=sys.stderr, flush=True)
    cols = list(rows[0].keys()) + [c for c in OUT_COLS if c not in rows[0]]
    counts = {}
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r, day in zip(rows, days):
            rec = link(by_cik[int(r["cik"])], r["cik"], day)
            counts[rec["status"]] = counts.get(rec["status"], 0) + 1
            w.writerow({**r, **rec})
    print(len(rows), "announcements written to", args.out)
    for k, v in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {v:>7}  {k}")


def selftest():
    def f(acc, form, fd, items, accepted):
        return {"accession": acc, "form": form, "filing_date": fd, "date": date.fromisoformat(fd), "items": items,
                "accepted": accepted, "i202": "2.02" in items}
    fil = [f("a-1", "8-K", "2015-04-28", "5.02", "2015-04-28T12:00:00.000Z"),
           f("a-2", "8-K", "2015-04-30", "2.02,9.01", "2015-04-30T20:05:00.000Z"),
           f("a-3", "8-K", "2015-04-30", "8.01", "2015-04-30T21:00:00.000Z"),
           f("a-4", "8-K/A", "2015-07-30", "2.02,9.01", "2015-07-30T11:00:00.000Z"),
           f("a-5", "8-K", "2015-10-29", "7.01,9.01", "2015-10-29T12:30:00.000Z"),
           f("a-6", "8-K", "2015-11-02", "2.02,9.01", "2015-11-02T15:00:00.000Z")]
    d = date.fromisoformat
    r = link(fil, 1, d("2015-04-30"))
    assert (r["accession"], r["days_to_filing"], r["n_8k_same_day"]) == ("a-2", 0, 2), r
    assert r["status"] == "Item 2.02 8-K on the announcement day" and r["timing"] == "after market close", r
    assert r["accepted_et"] == "2015-04-30 16:05", r                       # 20:05 UTC is 16:05 in New York in April
    assert link(fil, 1, d("2015-04-29"))["status"] == "Item 2.02 8-K the next day"
    assert link(fil, 1, d("2015-05-01"))["status"] == "Item 2.02 8-K 1 to 2 days earlier"
    r = link(fil, 1, d("2015-07-30"))
    assert (r["form"], r["timing"]) == ("8-K/A", "before market open"), r    # 11:00 UTC is 07:00 in New York
    r = link(fil, 1, d("2015-10-29"))                                        # item 2.02 four days later wins over 7.01
    assert (r["accession"], r["status"]) == ("a-6", "Item 2.02 8-K 2 to 6 days later"), r
    assert r["timing"] == "during market hours", r                            # 15:00 UTC is 10:00 in New York in November
    assert link(fil[:5], 1, d("2015-10-29"))["status"] == "8-K at the date without item 2.02"
    assert link(fil, 1, d("2016-02-01"))["status"] == "No 8-K within -2 to +6 days"
    assert link(None, 1, d("2016-02-01"))["status"] == "CIK not found on EDGAR"
    assert r["url"] == "https://www.sec.gov/Archives/edgar/data/1/a6/a-6-index.htm", r["url"]
    print("selftest passed")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", help="CSV with the columns cik and date (YYYY-MM-DD)")
    ap.add_argument("--user-agent", help='your name and email, as the SEC asks: "Name email@university.edu"')
    ap.add_argument("--out", default="links.csv")
    ap.add_argument("--cache", default="edgar_cache")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
    elif not a.input:
        ap.error("--input is required")
    else:
        run(a)
