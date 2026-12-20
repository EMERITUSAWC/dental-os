# Changes in 0.127: the TB treatment card

A TB unit keeps a treatment card for each person and checks who has stopped coming. This version adds that card to the TB register of 0.126.

## What a clinic can do

- **Record a dose** on an open case from the person's TB page: the day (today if left empty) and how it was taken: seen by a health worker, seen by
  a treatment supporter, seen on video, or taken alone. One dose per case per day.
- **Record today's dose for many people at once** on the TB treatment register: tick the people who came, pick how, and record. People who already
  have today's dose are skipped.
- **See the card**: the last dose, how many doses are recorded in the last 28 days and how many of those were seen, and every dose, with wrong
  ones struck out with a reason and kept.
- **See who may be lost to follow-up**: an open case is marked when 2 months or more have passed since the last dose (or since the start, with no
  dose recorded). The register shows how many are marked. The mark is a prompt to trace the person; the outcome stays the clinician's to record.

## Rules the code keeps

- No dose in the future, before treatment started, or on a case with an outcome or struck out. The database refuses two standing doses on one day.
- The 2 months are calendar months, the same rule as the lost to follow-up outcome of 0.126 (WHO: treatment interrupted for at least 2
  consecutive months).
- Doses move with their case in a record merge and are in the record copy.
- The activity log says a dose was recorded and how, never anything else.

## Not in this version

- No drug names, doses in milligrams, regimens or phases, no missed-dose reminders by text message, and no pill counts.

Source: the lost to follow-up definition read for 0.126 (MSF Tuberculosis guideline, table 17.6, adapted from WHO, 2020).

Tests: `tests/test_v127.py` (11). Of 27 deliberate breaks of the new code, 26 are caught; the one that gets through drops the removal of a person ticked twice, which the skip for a dose already recorded today covers anyway.
