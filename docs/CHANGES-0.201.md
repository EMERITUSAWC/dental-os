# Dental OS 0.201: outbreak watch

Two or more people on one ward with the same infection within a few days may be an outbreak, and the infection prevention team should look at once. Infection alerts were already kept (0.193). This step watches them for groups.

## What it does

- A manager sets the rule on a new page, Outbreak watch (`/infection/outbreaks`, linked from the isolation board): how many people (2 to 50) with new alerts of one condition on one ward, within how many days (1 to 90). No numbers are built in; without a rule, nothing is flagged. Both boxes blank takes the rule off.
- The watch looks at the alerts identified in the last so many days, up to today. An alert counts on the ward of the bed the person was in on the day it was identified (the latest bed stay on that day). Alerts with no bed that day are left out and counted in a line under the list; struck-out alerts are left out; cleared alerts still count, because they were new in that window.
- Each possible outbreak shows the condition, the ward and the number of people, then each person with the bed, the day it was identified, how it is known, and whether it began in hospital (identified on or after the third day of the stay, the day of arrival being day 1, as NHSN counts it). Bigger groups come first.
- The isolation board shows "Possible outbreaks" with the number, as a link, when there are any.
- Nothing is stored but the rule. The audit trail says `outbreak.rule` with the numbers. Never anything typed.

## Database

- `outbreak_rules`: one row per clinic; the database refuses people outside 2 to 50 and days outside 1 to 90.

## Not built

- No notice by message or email, no record of an outbreak declared and closed, no grouping by organism type or by lab result, and no grouping by the ward a person was on before.

## Tests

`tests.test_v201` (8 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v10 tests.test_v57 tests.test_v66 tests.test_v193 tests.test_v201`, 170 tests, OK (2 skipped), before the last checks were added to `tests.test_v201`; it was run again alone after (8 tests): OK.
- Deliberate breaks: 34 changes to the new code, one at a time. All 34 are caught, 6 of them only after checks were added (non-ASCII digits, a bed taken after the day, another clinic's alert, the second day of a stay, the days posted from the page, and the link on the board).
- PostgreSQL 16: see the pull request. It has not been tried in a real browser.

Source: CDC, NHSN Patient Safety Component Manual, January 2024, chapter 2 (hospital onset: on or after the third calendar day of admission, the day of admission being day 1).
