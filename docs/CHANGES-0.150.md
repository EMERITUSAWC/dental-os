# Changes in 0.150: a start day on each row of a tariff list

Since 0.133 a tariff list could be imported with one start day for the whole file. A payer's list often gives each group its own effective
date, so a file like that had to be cut into several files, one per day. This version lets the file carry the day on each row.

Numbered 0.150, not 0.137: another build had already used 0.136 to 0.144 on its own unmerged branch (`renumber-0.130-0.138`), so the next
free number on main would have collided with it.

## What a clinic can do

- **Add a starts on column to the import file** (managers). It is optional. The four columns that were needed (code, name, applies to, price)
  are still the only ones that must be there. The column can sit anywhere and can be called starts on, start, start date, starts, effective
  from, effective, effective date, from or valid from (capitals and underscores do not matter).
- **A row's own day beats the day given for the file.** A blank cell uses the day given for the file. With neither, the price changes at once,
  as before.
- **A group that is new takes its price at once**, whatever its row says, because it has no earlier price to keep. This is the same rule as 0.133.
- **A list for a payer** works the same way: the row's day dates that payer's price and the payer's single price stays for earlier days (0.134).
- **A bad day on one row** (not a real calendar day, a day typed another way such as 01/08/2026, or outside 2000 to 2100) is listed with its line
  number and the reason. That row is skipped and the others go in. A bad day given for the whole file still refuses the file, as before.
- **Excel dates work.** A date cell, with or without a time, and a day typed as text are both read. The time is dropped.
- **The result card** shows how many rows had a day of their own. It shows nothing about it when no row had one.

## Rules the code keeps

- Nothing is saved until the manager ticks Import for real. A check of the file saves nothing, and a failure part way saves nothing.
- A charge already made never changes. A visit that ended before a row's day is charged the old price, even if it is charged later.
- The day is checked as in 0.131: a real calendar day from 2000-01-01 to 2100-12-31, as year-month-day (a time after it is allowed only in a cell).
- The audit line says how many rows had their own day, for example `0 new, 2 changed, 1 not read, 2 with their own day`. It never holds a
  code, a name or a day typed by someone. With no row day the line is the same as before.
- The download stays four columns (0.136). A file taken out and brought back in is unchanged by this.
- No new table, no new column, so no privacy entry. One new French file, `i18n_fr_staff150.py`.

## What it does not do

- The download does not write a starts on column, so a list with several dated prices per group cannot be taken out and brought back in as one file.
- A row cannot remove a dated price. Use the Price changes section for that.
- A new group cannot be given a future price in one step: it takes the price now and the next list can date a change.
- The payer's own Price list page (`/finance/payers/<id>/fees`) lists ordinary treatments only. Tariff group prices, dated or not, are on the
  tariff page with the payer chosen. Earlier notes (0.134 and 0.136) said that page "still shows only the single price"; that was a misreading
  of the code, because groups are not on that page at all.

## What was checked

- Tests: 42 in `tests/test_v150.py`. 39 were written first and watched fail (24 failures and 6 errors on the first run, from the missing
  column and the missing count). 3 more were added after the break tests (below) and were not watched fail first; each was shown to catch
  the break it was written for. One of the first 39 had a wrong date in my own test (a visit finished today, after the row's day); I fixed
  the test, not the code.
- Run: `tests.test_v150` 42 OK; `tests.test_v09`, `test_v66`, `test_v94`, `test_v133`, `test_v134` and `test_v136` together 266 OK (2 skipped),
  on SQLite.
- Break tests: the new code was broken on purpose in 27 places (the column names, the time after a day, blank and spaces, the order of the
  row's day and the file's day, the count, the audit line, the result card and the help text). 23 were caught at once. 4 got past the first
  tests: 3 were real gaps (a time with seconds, a count that equalled the row count in my test data, and the help sentence) and now have
  tests that catch them; 1 changes nothing (a cell that is not text is read as blank either way).
- The whole suite, run once on the final code (main at 0.136 plus this version). SQLite: 123 modules, 3,119 tests, all passed. PostgreSQL 16:
  123 modules, 3,119 tests, all passed except `tests.test_v14`, which fails by design on a server built without ICU (28 tests, 1 failure).
  Only this change note was edited after the run.
- Not checked: the changed import form and result card have not been looked at in a real browser. GitHub Actions has never started a job
  (billing lock), so CI has not run on this. The start-day column was only tried with made-up lists, not a real NHIA file.
