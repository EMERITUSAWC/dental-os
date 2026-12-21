# Dental OS 0.202: critical lab results passed on in time

A critical lab result already raised an alert that stays open until a clinician records who was told (0.95). What nobody could see was how long each one waited. Each hospital says how quickly a critical result must reach someone who can act on it; this step lets the clinic set that time and shows who is past it.

## What it does

- A new page, Critical results: time to pass on (`/labtests/critical`, linked from the lab worklist), lists the open critical results with the minutes each has been open.
- A manager sets the clinic's time, in minutes from 1 to 1440. No number is built in; without a time, nothing is marked late. Past the time, the result is marked on this page and on the lab worklist ("Open so many minutes, past the clinic's time"). A result open exactly the set time is not yet late.
- The report gives, for a range of up to a year: the critical results raised, how many were passed on, how many are still open, the median minutes to pass one on, and how many were passed on within the set time (and the share of all raised).
- Alert times are kept by the database in UTC, so the minutes open and the report's dates are in UTC too, and the page says so.
- Nothing is stored but the setting. The audit trail says `lab.critical_minutes` with the minutes. Never anything typed.

## Database

- `lab_critical_settings`: one row per clinic; the database refuses minutes outside 1 to 1440.

## Not built

- No message, text or call when a result goes past the time, no escalation to a named senior, different times by test or by ward, and the alert times are not yet in the clinic's own time zone.

## Tests

`tests.test_v202` (4 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v10 tests.test_v57 tests.test_v66 tests.test_v95 tests.test_v202`, 175 tests, OK (2 skipped), before the last check was added to `tests.test_v202`; it was run again alone after (4 tests): OK.
- Deliberate breaks: 26 changes to the new code, one at a time. All 26 are caught, one of them only after a check was added (reading the UTC clock when no time is given).
- PostgreSQL 16: see the pull request. It has not been tried in a real browser.
