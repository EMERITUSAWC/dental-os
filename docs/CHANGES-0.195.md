# Dental OS 0.195: hand hygiene observations

Clean hands are the first measure against infections caught in hospital, and the WHO asks hospitals to watch and count hand hygiene on the wards. Until now there was nowhere to record those observations. This step adds them, on the WHO Hand Hygiene Observation Form.

## What it does

- Clinical staff start a session of observation on a ward (`/hand-hygiene`), now or at a time typed (not in the future).
- For each opportunity they record, as on the WHO form: the professional category of the health worker (nurse or midwife, auxiliary, medical doctor, other health worker), the WHO moments that apply (1 before touching a patient, 2 before a clean or aseptic procedure, 3 after body fluid exposure risk, 4 after touching a patient, 5 after touching patient surroundings, one or more), and the action: hand rub, hand wash or missed. Gloves are noted only when hand hygiene was missed while gloves were worn, as on the form.
- While the session is open, a mistaken opportunity can be struck out. The observer or a manager closes the session.
- The same page reports, for a range of up to a year: opportunities, actions and sessions, compliance overall, by ward and by category (actions times 100 divided by opportunities, as the WHO form counts it, to one decimal place), and for each moment the times it applied and the actions taken, and how often hand hygiene was missed with gloves on.
- No patient and no health worker is named, so this is staff practice data, not patient data, and it is not in the privacy lists.
- The audit trail says `hh.session`, `hh.opportunity` with the category and action, `hh.strike` and `hh.close`. Never anything typed.

## Database

- `hh_sessions`: one row per session of observation on a ward.
- `hh_opportunities`: the database refuses a category or action not on the list, an empty list of moments, and gloves noted with an action that was not missed.

## Not built

- No feedback form or poster for the ward, no targets, no observation of a named member of staff, and no link to infection rates.

## Tests

`tests.test_v195` (9 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v10 tests.test_v57 tests.test_v195`, 148 tests, OK (2 skipped), before the last test was added; `tests.test_v195` was run again alone after it: OK.
- Deliberate breaks: 40 changes to the new code, one at a time. 39 are caught (4 of them only after a test was added). The other one changes nothing a user can see: the clinic filter on an opportunity being struck out, whose session is checked against the clinic straight after.
- PostgreSQL 16: `tests.test_v195` (9 tests) and `tests.test_v57`, each in its own run, OK, on the branch with 0.193 to 0.195. The whole suite has not been run for this step yet. It has not been tried in a real browser.

Source: WHO Hand Hygiene Observation Form (revised August 2009).
