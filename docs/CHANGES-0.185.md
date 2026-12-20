# Dental OS 0.185: planning when an inpatient goes home

Beds free up when people go home. Until now nothing said when a person was expected to go, and nothing showed a person who was well enough to leave but still in a bed. This step adds an expected day of discharge and a "ready to leave" mark for inpatient stays.

## What it does

- From the bed board (a new column) or the person's going-home page, clinical staff set the expected day of discharge for an inpatient stay that is going on. The day cannot have passed and must be within a year.
- The day can be changed as the stay goes on. A change needs a reason from a list: still needs treatment here, waiting for a test or result, waiting for a review, waiting for care or a place outside, family or home not ready, waiting for transport, or other. Every change is kept with who and when, and the first day set is kept apart.
- A dentist or a manager marks the person ready to leave (clinically fit to go home), from a time given or now. Once only.
- An Expected discharges board (`/discharges`, linked from the bed board) lists inpatients who are here with their bed: those whose day has passed first, then today, tomorrow, later days and no day yet, and how many days each person has been ready to leave.
- The same page reports, for inpatient stays that ended in a range: how many ended, how many had an expected day, how many left on or before the first day set, how many were marked ready, the days in a bed after being ready, and the changes of day by reason.
- The audit trail says `discharge.expected_day` (with the reason code for a change) and `discharge.ready`, and nothing typed.

## Database

- `discharge_plans`: one per visit, with the first day, the current day, and when the person was ready and who said so. Patient data (privacy.DIRECT); a merge moves it to the kept record.
- `discharge_plan_changes`: every setting and change of the day with its reason. The database refuses a change without a reason and a first setting with one.

## Not built

- Day cases and emergency stays have no expected day (a day case goes home the same day).
- No message to the family or transport when the day is set.
- The ready mark cannot be taken back here.
- The delay after being ready is counted in whole days, not split by reason.

## Tests

`tests.test_v185` (7 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v57 tests.test_v81 tests.test_v185`, 197 tests, OK (2 skipped). `tests.test_v185` was run again alone after the last test changes: OK.
- Deliberate breaks: 49 changes to the new code, one at a time. All 49 are caught (10 of them only after tests were added for them).
- PostgreSQL 16: not yet run for this step. The whole suite has not been run for this step yet. It has not been tried in a real browser.
