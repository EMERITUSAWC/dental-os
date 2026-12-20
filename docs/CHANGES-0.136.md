# Changes in 0.136: the tariff list download for a day

Since 0.131 a tariff group's price can start on a day, and since 0.134 so can a payer's. The tariff page already showed "Price today" and
"Payer price today", but the CSV download still wrote the single price. A list taken out, checked and brought back in would have put the old
price back. This version makes the download carry the price in force on a day.

## What a clinic can do

- **Download the list for a day** (managers). On the tariff page a Prices on box, set to today, sits beside Download as CSV. The file has the
  same four columns the import reads (code, name, applies to, price), with the price in force on that day.
- **Download a payer's list.** With a payer chosen, the file carries what that payer pays on that day.
- **Name of the file.** The file name carries the day, for example `tariff-groups-2026-12-10.csv`.
- **A bad day** (not a real calendar day, a day with a time after it, or outside 2000 to 2100) goes back to the page with the reason. No file is
  made.

## How a price is picked

The same way a charge or a claim picks it, so the file never disagrees with what would be charged:

- Clinic list: the latest dated price (`tariff_prices`) that started on or before the day; if none, the group's own price.
- Payer list: the payer's latest dated price (`payer_fee_changes`) that started on or before the day; if none, the payer's single price
  (`payer_fees`); if the payer has none, the clinic's price in force on that day. This is `insurance.allowed_fee` with the day.
- With no day given, the day is today in the clinic's time zone.

## Rules the code keeps

- Only managers can download it (others get 403). It reads the clinic's own groups only.
- The day is checked as in 0.131: a real calendar day from 2000-01-01 to 2100-12-31, as year-month-day only.
- A payer that is not the clinic's is ignored, as before, and the clinic's own prices are written.
- Names are still made safe for spreadsheets (a name that starts with `=` gets a leading quote).
- A download changes nothing and writes no audit line. No new table, so no privacy entry.
- `export_csv(db, clinic, payer_id=None)` still works with two arguments: it then writes the price in force today. That is a change for a
  caller who relied on the single price. No such caller is left in the code.

## What it does not do

- The payer's own Price list page (`/finance/payers/<id>/fees`) still shows and edits the payer's single price, not the price in force today.
- The import still takes one start day for the whole file, not a start day per row.
- A file for a past day shows past prices. Bringing it back in with no start day changes the prices at once, as an import always did.

## What was checked

- Tests: 33 in `tests/test_v136.py`. 28 were written first and watched fail (18 errors from the missing day argument, 6 failures on the page
  and the file name). 5 more were added after the break tests (below) and were not watched fail first; each was shown to catch the break it
  was written for.
- Run: `tests.test_v136` 33 OK; `tests.test_v94`, `tests.test_v09`, `tests.test_v66` and `tests.test_v10` together 171 OK (2 skipped), on
  SQLite.
- Break tests: the new code was broken on purpose in 28 places (the day check and its default, which price is used, the payer path, the
  spreadsheet safety, the file name and type, the route's access, the form's fields and action). 21 were caught at once. 7 got past the first
  tests: 6 were real gaps (a cleared day box, the file type, the payer and the default day in the form, the form's action) and now have tests
  that catch them; 1 changes nothing (a group code cannot start with a character a spreadsheet reads as a formula, so making the code safe
  does nothing).
- The whole suite, run once on the final code (main at 0.135 plus this version). SQLite: 122 modules, 3,077 tests, all passed. PostgreSQL 16:
  122 modules, 3,077 tests, all passed except `tests.test_v14`, which fails by design on a server built without ICU (28 tests, 1 failure).
  Only this change note was edited after the run.
- Not checked: the new box on the tariff page has not been looked at in a real browser. GitHub Actions has never started a job (billing lock),
  so CI has not run on this.
