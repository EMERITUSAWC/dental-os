# Dental OS 0.247: bowel charts

Nurses can now keep a bowel chart for a person on a stay or in the emergency department.

## What it adds

- Each bowel movement is recorded with its Bristol stool type from 1 to 7, in the source's own words, the amount (small, medium or large), the colour, whether a sample was sent to the lab, and a short note.
- Types 1 and 2 are shown as in the constipation range and types 3 to 5 as in the ideal range, as the source says. Types 6 and 7 get no label, because the source does not give one (it says type 7 can also come with constipation, through overflow).
- A Bowel charts board, linked from the Wards page, lists everyone on a stay or in the emergency department, the longest since their last bowel movement (or since they arrived) first.
- No limit is set for how long without a bowel movement, or how many loose stools, need action: that stays with the clinic's own policy.
- The database checks the type, amount and lengths. The colour and the note stay with the record, never in the activity log, which keeps the type, the amount and whether a sample was sent. Merging two records moves the chart, and anonymising a person clears the colour and the note.

## Sources

- The Bristol stool types and the constipation and ideal ranges: Hertfordshire Partnership University NHS Foundation Trust, Bristol Stool Chart (read 26 December 2026).
- What a stool chart records (time, type, amount, colour, sample sent): Wirral Community Health and Care NHS Foundation Trust, infection prevention stool chart, November 2022 (read the same day).

## Clinical review

- No clinician has reviewed this chart yet. A nurse or doctor has to check its words, choices and pages against the clinic's own practice before it is used with patients. Only made-up data has been used.

## Not built

- Laxatives and enemas on the same chart (they are on the ward medicines page), a link to infection isolation, and a chart for children in nappies.

## Tests

`tests.test_v247` (6 tests). What was run: see the pull request.
