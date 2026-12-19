# Changes in 0.125: child welfare visits

Weighing children under five is the busiest part of a child welfare clinic (in Ghana, the CWC). This version records those visits.

## What a clinic can do

- **Record a child welfare visit** (clinical staff, not front desk) from the child's new Child welfare tab, for a child under five with a date of
  birth: the date (today if left empty), weight in grams, length or height in millimetres, and for a child of 6 to 59 months the mid-upper arm
  circumference (MUAC) in millimetres; whether there is oedema in both feet; whether vitamin A or a deworming dose was given; and a note.
- **See the weight change** since the visit before, on each visit.
- **See a mark** when a WHO criterion for severe acute malnutrition in children of 6 to 59 months is met: a MUAC below 115 mm, or bilateral pitting
  oedema. The mark is a prompt; what to do is the clinician's decision.
- **See the marked list** (Child welfare, linked from Antenatal care): children whose latest visit in the last 30 days was marked.
- **See the figures** on the Mother and child summary: visits, children seen, visits marked, vitamin A and deworming doses.
- A wrong visit is struck out with a reason and kept.

## Rules the code keeps

- A visit needs at least one measurement or something given, between the day of birth and the day before the fifth birthday, and not in the future.
- MUAC is taken only from 6 to 59 months (a month counted as 30 days, as in the immunisation schedule).
- The database itself refuses values out of range and a struck-out visit with no date.
- The activity log says whether the visit was marked (`sam` or `ok`), never a measurement or a note.
- Visits are in the child's record copy and move with a record merge. Anonymising clears the note.

## Not in this version

- No weight-for-age, length-for-age or weight-for-height against the WHO growth standards, and no growth chart: the WHO tables could not be fetched
  from this build machine, so they are left for a later step rather than typed from memory.
- No moderate malnutrition mark, because its cut-off was not on the WHO page read for this step.

Source read on 19 December 2026: WHO eLENA, "Identifying severe acute malnutrition in infants and children 6-59 months": "a mid-upper arm
circumference <115 mm" and "bilateral pitting oedema, should be referred for full assessment"
(https://www.who.int/tools/elena/interventions/sam-identification).

Tests: `tests/test_v125.py` (16). Of 43 deliberate breaks of the new service, all 43 are caught.
