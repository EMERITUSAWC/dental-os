# Changes in 0.99: a coded problem list and disease registers

This is the first step towards population health. Until now a person's long-term conditions were scattered across notes and
diagnoses on visits. This version gives each person a problem list coded in ICD-10, and builds four disease registers from it, so a
clinic can see everyone with diabetes, high blood pressure, asthma or COPD and who is due a review.

## What a clinic can do

- **Keep a problem list** for each person (clinical staff): add a problem by its ICD-10 code, with the day it began if known, and mark
  it resolved. A code on the clinic's diagnosis list takes its title from there; any other code needs a typed title.
- **See the registers** on the new Disease registers page: how many people are on each register and how many are due a review, and for
  each register a list of people with their codes, last review and next review date, the most overdue first.
- **Record a review** from the register or from the person's problem list. One review per person, register and day.
- **Set how often each register is reviewed** (managers), from 1 to 60 months. The default is 12 months.

## Which codes put a person on a register

The code groups follow the ICD-10 blocks as published by NHS Digital's ICD-10 browser:

| Register | Codes | Source block |
| --- | --- | --- |
| Diabetes | E10 to E14 | E10-E14 Diabetes mellitus |
| High blood pressure | I10, I11, I12, I13, I15 (I14 is not used) | I10-I15 Hypertensive diseases |
| Asthma | J45, J46 | J40-J47 Chronic lower respiratory diseases |
| COPD | J41 to J44 | J40-J47 Chronic lower respiratory diseases |

J40 (bronchitis not said to be acute or chronic) and J47 (bronchiectasis) are not on any register. A person is on a register while they
have at least one open problem with one of its codes.

## Rules the code keeps

- One open problem per code per person, held by the database. A resolved problem can be added again.
- A problem cannot be resolved before it began, and no date can be in the future.
- Front desk staff cannot change the problem list or record a review. Only a manager sets review intervals.
- Archived records cannot take new problems, and archived people do not appear on registers.
- The activity log says what happened (`problem.add`, `problem.resolve` with the code, `register.review` with the register), never
  typed titles.
- Anonymising a person clears the typed titles of their problems and keeps the codes.

## Not in this version

- Only four registers, with fixed code groups. No clinic-made registers, and no registers for kidney disease, heart failure, mental
  health or pregnancy.
- A review is a date only. No review template, no readings (blood pressure, HbA1c, peak flow) and no targets met.
- No recall letters or text messages to people who are due.
- Problems are not yet drawn in from visit diagnoses or outside records.

Sources checked on 13 December 2026:
- https://classbrowser.nhs.uk/ICD-10-5TH-Edition/vol1/block-e10-e14.htm
- https://classbrowser.nhs.uk/ICD-10-5TH-Edition/vol1/block-i10-i15.htm
- https://classbrowser.nhs.uk/ICD-10-5TH-Edition/vol1/block-j40-j47.htm

Tests: `tests/test_v99.py`.
