# Dental OS 0.248: blood glucose charts

Nurses can now keep a finger-prick blood glucose chart for a person on a stay or in the emergency department.

## What it adds

- Each reading is in mmol/L to one decimal place, from 1.0 to 40.0 (the range the vital signs page already takes), with a ketone reading if one was taken (0.0 to 9.9 mmol/L).
- A manager sets the clinic's own range on the Blood glucose charts page. Until they do, no reading is marked low or high, and no number is suggested, because the right range depends on the person and on the clinic's own diabetes policy.
- A reading below or above the clinic's range is marked, and needs a short note of what was done. A recheck time can be given.
- Each reading keeps the range it was judged against, so changing the range later does not change earlier readings.
- A Blood glucose charts board, linked from the Wards page, lists everyone on a stay or in the emergency department with a reading: readings outside the range first, then rechecks that are overdue, then the rest.
- The database checks the reading, the ketones, that the mark matches the range kept with it, that a reading outside the range has its note, and that a recheck comes after the reading. The note stays with the record, never in the activity log, which keeps only the reading and its mark. Merging two records moves the chart, and anonymising a person clears the note.

## Clinical review

- No clinician has reviewed this chart yet. A nurse or doctor has to check its words, choices and pages against the clinic's own practice before it is used with patients. Only made-up data has been used.

## Not built

- Insulin doses on the same chart (they are on the ward medicines page), a separate range for each person, and readings in mg/dL.

## Tests

`tests.test_v248` (7 tests). What was run: see the pull request.
