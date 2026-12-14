# Changes in 0.104: three tests that depended on the time of day

Three tests passed at midday and failed at other times. They make a record "some minutes or hours ago" and then look for it under today's date or this week.
Near midnight, or early on a Monday, "some minutes ago" is on another day or in another week, so the test looked in the wrong place. The program was right
each time. The tests were wrong. No application code, no screens and no schema were touched.

## What was found

I stopped the clock (with the `freezegun` package, used only to check this, not added to the project) and ran the original tests at the bad times:

- `tests.test_v19`, `ClockTests.test_in_out_and_week`: failed at Monday 14 December 2026, 03:37 (an `IndexError`: the shift began 8 hours 30 minutes earlier,
  which is in the week before, and the test read this week). It passed at 12:00.
- `tests.test_v16`, `BoardTests.test_arrive_seat_and_leave`: failed at Tuesday 15 December 2026, 00:05 (`0 != 1`: the appointment, made 20 minutes in the past, was
  on yesterday's board, and the test read today's). It passed at 12:00.
- `tests.test_v86`, `Pages.test_the_report_page_shows_the_figures`: a third one of the same kind, found while checking the others. At 00:05 the arrival 40 minutes
  earlier was on the previous day, and the report was asked for today only, so the figure "30" was not on the page.

`CLAUDE.md` had named `test_v42` (the lock tests) as a possible fourth. It passed at both bad times, so it was left alone.

## What was changed (tests only)

- `tests/test_v16.py`: the board is read for the day the appointment starts on, not for today.
- `tests/test_v19.py`: the week is the Monday week of the day the shift began, not of today.
- `tests/test_v86.py`: the report runs from the day of the arrival to today.

## What was run

- With the clock stopped, the fixed tests passed at the times that broke them: `test_v19` at Monday 03:37, 08:29, 12:00 and Sunday 23:50; `test_v16` at Tuesday
  00:05, 00:19, 12:00 and 23:59; `test_v86` at Tuesday 00:05, 00:39 and 12:00.
- The whole suite on SQLite (96 modules, 2,412 tests) with the clock stopped at Monday 14 December 2026, 00:05, the worst case for all three: just after midnight
  and early on a Monday. 93 modules passed. Three failed: `test_v08` (webhooks), `test_v25` (the imaging folder agent) and `test_v77` (the HL7 sender). Those
  three failures come from my checking tool, not from the tests or the program: the tool stops Python's clock, but SQLite's own clock (`datetime('now')`) and
  the dates on files cannot be stopped. With the clock stopped in the past, a queued message looks "not due yet" and a new file looks "from the future".
  Each of the three passes with the clock stopped at the real time or just ahead of it (`test_v25`, the webhook tests of `test_v08` and `test_v77` were run
  that way), and with the normal clock. I have not shown that these three modules are free of midnight faults, only that they did not fail for that reason.
- `test_v16`, `test_v19` and `test_v86` on PostgreSQL: all passed (30, 15 and 113 tests).

## Not in this version

- I did not look for every test that could depend on the time of day. I checked the ones named in `CLAUDE.md` and the ones that failed. A search of the other
  tests for date offsets has not been done.
- Nothing has run in GitHub Actions (the account is locked for billing).
