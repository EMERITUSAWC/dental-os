# Dental OS 0.196: surgical site infection checks

An infection of the wound after an operation is one of the commonest infections caught in hospital, and most show only after the person has gone home. A hospital can only count them if someone checks each wound for some weeks after the operation. Until now there was nowhere to record those checks. This step adds them.

## What it does

- Once a person has left the theatre, clinical staff record a wound check on the theatre case (`/theatre/case/<id>/wound`): the date, how the wound was seen (on the ward, at a clinic or by phone), and the type of infection found, as the CDC's NHSN names them: superficial incisional, deep incisional, organ or space, or none. The date cannot be before the operation or in the future.
- A dentist or a manager can strike out a mistaken check, with a reason from a fixed list (wrong case, entered in error). It stays on the record, struck out.
- A manager sets how many days after the operation the clinic follows each case, from 1 to 90 (`/theatre/ssi`). NHSN follows most procedures for 30 days and those with an implant for 90; no number is built in, and until a manager sets one the board shows nothing.
- The board (`/theatre/ssi`) lists the cases inside that window with no check yet, and the cases where an infection was found, with the worst type found and the day after the operation.
- The same page reports, for a range of up to a year: the operations, how many were checked, how many had an infection, the rate (infections times 100 divided by operations, to one decimal place), and the count by the worst type found. Only cases that reached patient out are counted.
- The theatre day list links to the board.
- `ssi_checks` is patient data: it is in the privacy lists (cleared with the record on anonymise) and is moved when two records are merged.
- The audit trail says `ssi.check` with how and the type, `ssi.strike` with the reason, and `ssi.days`. Never anything typed.

## Database

- `ssi_checks`: one row per check. The database refuses a way of seeing or a type not on the list, and a reason not on the list.
- `ssi_settings`: one row per clinic; the database refuses days outside 1 to 90.

## Not built

- No wound photographs, no NHSN criteria checklist (signs, cultures, who diagnosed it), no procedure groups or risk index, no rates by surgeon or procedure, and no link to the infection alerts board.

## Tests

`tests.test_v196` (10 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v10 tests.test_v57 tests.test_v196`, 149 tests, OK (2 skipped), before the last test was added; `tests.test_v196` was run again alone after it (10 tests): OK.
- Deliberate breaks: 35 changes to the new code, one at a time. All 35 are caught, 7 of them only after the last test was added (another clinic's case, a case not yet out of the theatre, a date like 2026-12-9, the worst type found, cases not finished in the report and board, a case with no infection on the board, and the days typed on the page).
- PostgreSQL 16: see the pull request. First built as 0.191 and renumbered to follow 0.151 to 0.195. It has not been tried in a real browser.

Source: CDC, NHSN Patient Safety Component Manual, chapter 9, Surgical Site Infection Event (SSI), January 2024 (superficial incisional, deep incisional and organ or space SSI; 30 or 90 day surveillance by procedure).
