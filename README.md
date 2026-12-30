# edgar-8k-earnings-linker

Find, for each earnings announcement of a US listed firm, the 8-K filing on SEC EDGAR that carries the press release.

Firms furnish their earnings press release to the SEC in an 8-K under **Item 2.02, Results of Operations and Financial Condition**. Research datasets usually give only an announcement date. This script turns a list of `cik, date` pairs into a list of filings, with the accession number, the acceptance time and the link.

## What it does

For every row it looks at the firm's 8-K filings from two days before to six days after the date and picks one in this order:

1. an 8-K with item 2.02 on the day, then the next day, then 2 to 6 days later, then 1 to 2 days earlier;
2. an 8-K/A with item 2.02, in the same order;
3. any 8-K on the day or the next day (reported as "without item 2.02").

Each row gets a `status`, so the cases that need a second look are easy to filter.

| Column | Meaning |
|---|---|
| `status` | which rule matched, or why nothing was found |
| `accession`, `form`, `filing_date`, `items` | the filing |
| `days_to_filing` | filing date minus announcement date |
| `accepted_et` | EDGAR acceptance time, New York time |
| `timing` | before market open (before 9:30), during market hours, after market close (16:00 or later) |
| `n_8k_same_day` | 8-K and 8-K/A filings of the firm on the day of the chosen filing |
| `url` | filing index page |

## Use

```bash
python link_8k.py --input examples/announcements.csv \
    --user-agent "Your Name your.email@university.edu" --out links.csv
```

The input is a CSV with the columns `cik` and `date` (`YYYY-MM-DD`). Any other column is copied to the output. A CIK is a number, with or without its leading zeros (`320193`, `0000320193`). A line whose CIK or date cannot be read stops the run with its line number, before any request is made.

At the end the script prints how many announcements fell under each `status`.

The SEC asks automated clients to identify themselves with a name and an email address and to stay under 10 requests per second. The script sends the User-Agent you give it, waits between requests and caches the filing lists on disk, so a second run makes no new requests.

Python 3.9 or newer, standard library only, on Linux, macOS and Windows. Python on Windows has no time-zone database of its own; there the script converts the acceptance times by the United States daylight-saving rules in force since 1987 (with the `tzdata` package installed, the database is used as elsewhere).

## Next step

The `url` column of the output is the input of [earnings-release-passages](https://github.com/aalemoro/earnings-release-passages), which reads the press releases and extracts the sentences about currency, inflation, GDP and the economy.

## Tests

```bash
python link_8k.py --selftest
pip install pytest && pytest
```

The tests need no network. A stand-in answers in place of EDGAR with filing lists in the shape of `data.sec.gov/submissions`, so the script runs from the input file to the output file: the request and its User-Agent, the cache, the older filing files of a long-lived firm, a CIK that EDGAR does not know. The selection rules and the conversion to New York time have cases of their own, around both changes of the clock, and the built-in daylight-saving rules are compared with the time-zone database for every hour from 1993 to 2030. CI runs all of it on Linux (Python 3.9, 3.10, 3.12) and on Windows.

## Limits

- The CIK must be right. Matching firm names to CIKs is a separate problem and is not solved here.
- The announcement date in commercial datasets is sometimes off by a day; the window absorbs that, and `days_to_filing` shows it.
- A few firms announce through a press release that is never filed under item 2.02. They come out as "No 8-K" or "without item 2.02".
- Acceptance stamps in the EDGAR submissions API are in UTC; the script converts them to New York time.
- The tests and CI never contact EDGAR: a live run needs a name and an email address of the person who runs it. What they check is the script against filing lists written in the API's shape, not the API itself.
- A filing is chosen by its items and its day. The script does not open the filing, so it does not check that exhibit 99.1 is an earnings release.

## License

MIT. Copyright (c) 2026 Alessandro Gaudio. See [LICENSE](LICENSE).

Built with AI assistance.
