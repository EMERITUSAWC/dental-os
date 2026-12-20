# Changes in 0.165: falls in hospital

Falls are among the most common incidents on hospital wards. Wards (0.81), nursing (0.90) and the safety steps since 0.161 had no falls
assessment and no record of what happened after a fall. This version adds both.

## What changes

- **Falls in hospital** pages (`/falls`, linked from the wards page), for clinical staff:
  - on an inpatient stay or day case, a clinician records each falls assessment: which of the six audited parts were done (vision, lying and
    standing blood pressure, a delirium screen with the 4AT, a medicines review, walking and transfers, continence), and for a person aged 50 to
    64 the condition that raises their risk;
  - each fall during the stay: when, whether the person was checked for injury before being moved, any signs of a fracture or spinal injury
    and then whether they were moved with safe manual handling, a head injury, and whether the fall is fast-tracked (signs of injury or a head
    injury always are; a clinician can also fast-track a person highly vulnerable to injury or who could not be moved);
  - a dentist or a manager records the medical examination and the harm the fall caused (none, low, moderate, severe, death).
- **Board**: people 65 or over with no assessment yet, assessments due again (more than 7 days old, or older than a fall), and falls waiting for
  the medical examination with the time it is due (12 hours, or 30 minutes when fast-tracked) and an overdue mark.
- **Falls report** for up to a year: stays of people 65 or over, the share assessed and the share with a good assessment (5 or more of the 6
  parts), the falls, with signs of injury, with a head injury, the share checked before moving, the share examined in time, the falls not yet
  examined, and the falls by harm.

## Rules the code keeps

- The assessment is for people aged 50 or over; aged 50 to 64 it needs the condition; at least one part must be done; no assessment before the
  stay began or the last one; the first on a stay is the admission one.
- Safe handling is recorded only when there were signs of injury; one fall per stay per minute; the examination only once, not before the fall.
- The database refuses an assessment with no part done, a second admission assessment on a stay, safe handling without signs of injury, a fall
  with signs of injury or a head injury that is not fast-tracked, an examination without its time, examiner and harm, an examination before the
  fall, and two falls at the same minute on one stay.
- The activity log says what happened (the number of parts done, a fast-track, the harm), never the condition written. Anonymising a person
  clears the condition.

## Sources

- NICE guideline NG249, Falls: assessment and prevention in older people and in people 50 and over at higher risk (2025): offer a
  comprehensive falls assessment to people in hospital inpatient settings.
- Royal College of Physicians, National Audit of Inpatient Falls, comprehensive falls assessment for inpatients: inpatients 65 or over, and 50 to
  64 with a condition that raises the risk; the six audited parts; 5 or more of the 6 counts as a high-quality assessment; repeat weekly or
  sooner after a fall or a change in condition.
- NICE quality standard QS86, Falls in older people, statements 4 to 6 (2015): check for signs of fracture and potential for spinal injury
  before moving, move with safe manual handling, and a medical examination; its post-fall protocol puts the examination within 12 hours, or 30
  minutes if fast-tracked.

## Not in this version

- No falls per 1,000 bed days, no lying and standing blood pressure readings or 4AT score stored with the assessment, no care plan from the
  assessment, no link to the incident log, and no head injury pathway (scan timing).

Tests: `tests/test_v165.py` (11). Run alone, and with `tests.test_v09` and `tests.test_v57`, on SQLite: all passed. All 85 deliberate breaks of
the new code are caught. Not yet run on PostgreSQL or in a browser.
