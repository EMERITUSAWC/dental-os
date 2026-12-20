# Dental OS 0.182: how urgent an operation is

Since 0.87 a theatre case has a priority (elective, urgent or emergency). That says what kind of case it is, but not how soon it must happen, and the record did not say when the decision to operate was made. Hospitals in the UK, and many elsewhere, use the NCEPOD Classification of Intervention for this. This step adds it.

## What it does

- On a booked case, a dentist or a manager records the urgency from the case's Urgency page, linked from the theatre list: 1 Immediate, 2 Urgent, 3 Expedited or 4 Elective, and when the decision to operate was made (now when left blank). The page shows the four categories with NCEPOD's own description and timing.
- The urgency can be changed until the person is brought in. The time of the decision stays unless a new one is given. A cancelled case cannot be given one.
- NCEPOD gives the timing in words only ("within minutes", "within hours", "within days", "planned"), so no number is built in. A manager can set the clinic's own target in minutes for categories 1 to 3, or leave it blank.
- A Waiting for urgent surgery board (`/theatre/urgent`) lists booked cases in categories 1 to 3 whose person has not been brought in, most urgent first, then longest waiting, with the minutes since the decision and a badge when the clinic's target is passed.
- The theatre report adds, for decisions made in the range and for each category: decisions, how many reached theatre, were cancelled or still wait, the median minutes from decision to the person being brought in, and how many were within the clinic's target.
- The audit trail says `theatre.urgency` with the category code (and the old one when it changed) and `theatre.urgency_target` with the category, and nothing typed.

## Source

The National Confidential Enquiry into Patient Outcome and Death, The NCEPOD Classification of Intervention, ncepod.org.uk/classification.html (read 20 December 2026). The descriptions and timings on the page are copied word for word.

## Database

- `theatre_urgency`: one row per case, with the category and the time of the decision. It follows the case (privacy.CHILD), so a merge keeps it with the case.
- `theatre_urgency_targets`: one target per clinic for each of categories 1 to 3, from 1 to 20160 minutes (14 days). The database refuses any other category or number.

## Not built

- The urgency does not change the booking itself: an immediate case does not move other cases off the list (no emergency pre-emption yet).
- The 0.87 priority and the NCEPOD category are kept apart and not checked against each other.
- No alert is sent when a target is passed; the board shows it.

## Tests

`tests.test_v182` (9 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v57 tests.test_v87 tests.test_v181 tests.test_v182`, 264 tests, OK (2 skipped). `tests.test_v182` was run again alone after the last test changes: OK.
- Deliberate breaks: 55 changes to the new code, one at a time. All 55 are caught.
- PostgreSQL 16: the same nearby run, 264 tests, OK (6 skipped).
- The whole suite has not been run for this step yet. It has not been tried in a real browser.
