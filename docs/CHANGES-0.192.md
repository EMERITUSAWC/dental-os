# Dental OS 0.192: ward staffing

A ward is safe when there are enough nurses for the people in its beds. The bed board showed the patients but not who was looking after them. This step adds shifts on each ward and shows each ward against its own targets.

## What it does

- On Ward staffing (`/wards/staffing`, linked from the bed board), a manager adds a shift: a ward, a member of staff, a role (nurse, midwife, nursing assistant, doctor or other), a start and an end. A person is on one shift at a time, a shift lasts at most 16 hours, and shifts can be planned up to 62 days ahead. A shift can be cancelled with a reason (off sick, on leave, moved to another ward, not needed, other) and is kept.
- For each ward, a manager can set two targets: the most patients for each registered nurse or midwife on duty, and the fewest registered nurses or midwives on duty. Either can be blank. No numbers are built in, because safe staffing levels are set by each country, hospital and ward.
- The board shows each ward in use with the patients in its beds now, who is on duty now, how many are registered, the patients for each registered member, and a flag when the ward is below its minimum or has too many patients for each registered member (including patients with no registered staff at all). Without targets, nothing is flagged.
- The page lists the shifts now and to come, and the staffed hours by role for each ward over a range of days (a shift across midnight is split between the days).
- The audit trail says `wardstaff.shift` with the role, `wardstaff.cancel` with the reason and `wardstaff.targets`, and nothing typed.

## Database

- `ward_shifts`: shifts, staff data and not patient data. The database refuses a shift that does not end after it starts, a role or reason not on the list.
- `ward_staff_targets`: one row per ward. The database refuses a target outside 1 to 50 and a row with no target.

## Not built

- No rota patterns or swaps, no skill mix beyond the roles, no acuity weighting, and no link from the readings or the board to how many staff a ward needs.
- No message to staff about their shifts.

## Tests

`tests.test_v192` (7 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v57 tests.test_v81 tests.test_v192`, 197 tests, OK (2 skipped). `tests.test_v192` was run again alone after the last test changes: OK.
- Deliberate breaks: 42 changes to the new code, one at a time. All 42 are caught (7 of them only after tests were added for them).
- PostgreSQL 16: not yet run for this step. The whole suite has not been run for this step yet. It has not been tried in a real browser.
