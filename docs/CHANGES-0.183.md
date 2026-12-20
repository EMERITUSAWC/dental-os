# Dental OS 0.183: a sepsis screen from the nursing readings

The sepsis screen (0.160) asked the clinician to type the NEWS2 score, though the nurses had usually just worked it out from a set of readings (0.90). Typing it again is slower and can go wrong. This step lets the screen take the score from the readings.

## What it does

- On the person's Sepsis screens page, when the visit going on has nursing readings, a list offers the sets not struck out, newest first, with their time and NEWS2. Picking one fills the score from it; the score box can be left blank.
- The set must be from the same visit, not struck out, and taken at or before the time of the screen. If a score is typed as well, it must be the same as the set's.
- The set is kept with the screen. The screen then shows "From the readings taken at" with the time, and a "Scored 3" mark naming any single reading that scored 3 (breathing rate, oxygen level, top blood pressure, pulse, consciousness, temperature).
- NICE NG253 counts a single parameter scoring 3 among the high-risk criteria when the infection causes it. Whether it does stays the clinician's call, so the high-risk box is not ticked for them; the mark is there so it is not missed.
- If the set is struck out later, the screen says so and keeps the score it was made with.
- A screen with a typed score works as before.

## Database

- `sepsis_screen_readings`: one row per screen made from readings, with the set's id. One per screen (the database enforces it). It follows the screen (privacy.CHILD).

## Not built

- The screen does not start by itself from a high NEWS2 on the nursing page.
- No link the other way: the nursing page does not show that a set was used for a screen.

## Tests

`tests.test_v183` (10 tests). The 0.160 tests still pass.

What was run:

- SQLite: `tests.test_v09 tests.test_v57 tests.test_v90 tests.test_v160 tests.test_v183`: see below once run. `tests.test_v183` and `tests.test_v160` alone: OK.
- Deliberate breaks: 25 changes to the new code, one at a time. 23 are caught. The two left change nothing a user can see: dropping the clinic check on the set of readings (a set from another clinic is on another visit, which is refused anyway), and keeping a typed score that equals the set's score.
- PostgreSQL 16: not yet run for this step. The whole suite has not been run for this step yet. It has not been tried in a real browser.
