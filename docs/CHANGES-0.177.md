# Changes in 0.177: emergency department flow times

**Partly folded in at the merge (20 December 2026).** This step was first built as 0.166 on its own branch. Main already had another build's 0.130, which records the senior review and the bed request in `ed_milestones`, a table of the same name. So this step's own recording (its `ed_milestones` table, the Senior review and bed page and its two forms) was taken out, and the Waiting for admission page and its report now read 0.130's times. What stays: the people with a decision to admit still in the department, the 12-hour mark, and the report of waits from the decision to the bed request and to admission. The text below is the step as first built.

The emergency pages (0.86) record arrival, the first clinician contact and the decision. They had no senior review, no bed request and no view
of the wait between a decision to admit and admission. This version adds them.

## What changes

- **Senior review and bed** page for each emergency visit (`/ed/<id>/flow`, linked from the person's emergency page): arrival, first seen,
  the decision, the senior review and the bed request.
  - a dentist or a manager records the senior review, once, not before the first clinician contact;
  - after a decision to admit, a clinician records the bed request, once, not before the decision.
- **Waiting for admission** (`/ed/admissions`, linked from the emergency department page): people with a decision to admit who are still in the
  department, the minutes since the decision, the bed request, and a mark once the wait passes 12 hours.
- **Report** for up to a year: decisions to admit, how many had a bed request and the median minutes to it, how many were admitted and the
  median minutes from the decision to admission, how many waited over 12 hours, and for arrivals the share with a senior review and the median
  minutes from arrival to it. Admission is the end of the emergency visit as admitted.

## Rules the code keeps

- One senior review and one bed request per visit; both only while the emergency visit is going on. The database refuses a second of either.
- The activity log says what was recorded, with no words typed.

## Source

- NHS England, A&E Attendances and Emergency Admissions, monthly return definitions v5.0 (2020): the decision to admit, and the 12-hour measure
  from the decision to admit to admission.

## Not in this version

- No pausing of the four-hour clock, no bed manager's view across wards, no ambulance or theatre wait in the same report, and the 12-hour mark
  cannot be changed per clinic.

Tests: `tests/test_v177.py` (7), plus `tests.test_v86`, `tests.test_v09` and `tests.test_v57`, on SQLite: all passed. All 36 deliberate breaks
of the new code are caught. Not yet run on PostgreSQL or in a browser.
