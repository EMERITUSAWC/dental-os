# Dental OS 0.198: infection prevention summary by month

An infection prevention committee looks at the same few numbers every month. They were on four different pages. This step puts them in one table, month by month, with a spreadsheet copy to take to the meeting.

## What it does

- A new page (`/infection/summary`, linked from the isolation board) shows, for each month in a range of up to twelve (the last twelve months by default):
  - new infection alerts and how many began in hospital (from the isolation board report, 0.193);
  - operations, wound infections and the rate per 100 operations (from the wound checks report, 0.196);
  - line days, central line-associated bloodstream infections and the rate per 1,000 line days, and catheter days, catheter-associated urinary tract infections and the rate per 1,000 catheter days (from 0.197);
  - hand hygiene opportunities and compliance (from 0.195).
- The last row gives the whole range, taken from each report for the whole range, not added up from the months.
- Each figure comes from that measure's own report for the same dates, so the numbers match the page they come from. A blank rate has nothing to divide by.
- "Download as a spreadsheet" gives the same table as a CSV file, one row per month and a last row named "all".
- Nothing is stored and no person is named. Clinical staff only.

## Not built

- No charts, no targets or alerts when a rate goes up, no split by ward, and no comparison with national figures.

## Tests

`tests.test_v198` (5 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v10 tests.test_v57 tests.test_v66 tests.test_v198`, 152 tests, OK (2 skipped), before the last tests were added to `tests.test_v198`; it was run again alone after (5 tests): OK.
- Deliberate breaks: 35 changes to the new code, one at a time. 34 are caught (2 only after tests were added: operations counted from the checked cases, and the default range). The other one, writing None in the spreadsheet as an empty cell by hand, changed nothing because the CSV writer already does it, so that line was simplified.
- PostgreSQL 16: see the pull request. It has not been tried in a real browser.
