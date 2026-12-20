# Dental OS 0.181: the recovery room

After an operation the person goes to recovery (the post-anaesthesia care unit) until they are well enough to go to a ward, the day unit or home. Until now the record stopped when the person left the theatre. This step adds recovery.

## What it does

- After the person has left the theatre, a clinician records their arrival in recovery from the theatre list (Arrived in recovery). The time cannot be before they left the theatre or in the future. One stay per case.
- The stay page scores the person on the Aldrete scoring system, as often as needed: activity, respiration, circulation, consciousness and oxygenation, each 0, 1 or 2, with the wording shown beside each choice. The total is kept.
- Leaving recovery for a ward, the day unit or home needs the latest score, taken at or before the time they leave, to be 8 or more. Going to intensive care or back to theatre is allowed at any score, because it is a move to more care. The score at the time is kept with the stay.
- A Recovery room board (`/theatre/recovery`) lists everyone in recovery, longest first, with minutes since arrival, the latest score and a mark when they are ready to leave.
- The theatre report adds recovery stays begun in the range: how many, how many are still in, the median minutes in recovery and where people went.
- The audit trail says `recovery.arrive`, `recovery.score` (with the total) and `recovery.discharge` (with where to), and nothing typed.

## Sources

- StatPearls, "Aldrete Scoring System" (NCBI Bookshelf, updated 8 July 2023): Table 1 gives the five criteria and the wording for 2, 1 and 0, with oxygen saturation in place of colour ("Aldrete substituted pulse oximeter readings for the color parameter in 1995"), and "A score of 8 or higher indicates that a patient is suitable for discharge from the PACU." https://www.statpearls.com/point-of-care/155763
- The same table with oxygen saturation appears in Anesthesia Essays and Researches (2019; 13(1): 57 to 62).

## Database

- `recovery_stays`: one per case, arrival, and when leaving, the time, where to and the score then. The database refuses a stay left before it began, a place not on the list, and leaving for a ward, the day unit, home or another place with a score below 8.
- `recovery_scores`: the five criteria 0 to 2 and the total, which the database checks is their sum.
- Privacy: `recovery_stays` is in `DIRECT`, `recovery_scores` is its child. A merge moves the stay to the kept record.

## Not built

- The modified Aldrete score for day surgery discharge home (dressing, pain, walking, feeding, urine, 18 or more) is not built. Here leaving for home uses the same score of 8 or more.
- No pain score, no nausea score, no observations chart in recovery (the nursing readings, 0.90, can be used), and no time limit on the last score.
- Recovery beds or bays are not tracked.

## Tests

`tests.test_v181` (8 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v57 tests.test_v87 tests.test_v180 tests.test_v181`, 263 tests, OK (2 skipped). `tests.test_v181` was run again alone after the last test changes: OK.
- Deliberate breaks: 45 changes to the new code, one at a time. 43 are caught. The two left change nothing a user can see: one drops the check that the case is done (a case cannot have a patient-out time without being done), and one rewrites the total in a way that gives the same number.
- PostgreSQL 16: the same nearby run, 263 tests, OK (6 skipped).
- The whole suite has not been run for this step yet. It has not been tried in a real browser.
