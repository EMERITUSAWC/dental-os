# Dental OS 0.174: surgical counts

Theatre had the WHO checklist steps (sign in, time out, sign out) but nothing to record the counts of swabs, sharps and instruments. A swab or instrument left inside a person is an NHS England never event. This step adds the counts and ties them to the sign out check.

## What it does

- A counts page for each theatre case (`/theatre/case/<id>/counts`), linked beside the anaesthetic record on the theatre list and the person's theatre page.
- While the person is in theatre and before the sign out check, a clinician records:
  - the baseline count, once, before the operation: swabs, sharps and instruments;
  - items added to the field during the operation;
  - closing counts before closing a cavity, before wound closure, at skin closure and at a staff handover.
- Each count is made by two people: the clinician who records it and a second clinician named on it. The same person cannot be both, and the database refuses it too.
- A closing count is correct when each of the three numbers equals the baseline plus what was added. The page shows what is expected.
- A wrong closing count can be followed by a new count that matches, or a dentist or a manager (the surgeon) records how it was resolved: the item found and accounted for, or a radiograph that shows no item left, with a note of what was done. A wrong count is resolved once.
- Once a baseline exists, the sign out check is refused until the last closing count is correct or resolved: "Do the closing count before the sign out check." or "The closing count does not match. Search, count again, or have a dentist or a manager record how it was resolved."
- A case with no baseline signs out as before, so clinics that keep counts on paper are not blocked. The theatre report shows, for cases signed out in the range, how many had counts, how many were signed out with no count, how many had a count that did not match, and how many were resolved by a radiograph.
- The audit trail says `theatre.count_baseline`, `theatre.count_added`, `theatre.count_closing` (with "wrong" when it did not match) and `theatre.count_resolved` with how; never a number or a note.

## Sources

- WHO Surgical Safety Checklist, sign out: the nurse confirms the "completion of instrument, sponge and needle counts" (as quoted in the checklist's Wikipedia article; the WHO PDF could not be opened from here).
- Pennsylvania Patient Safety Authority, advisory on retained surgical items (June 2009), after the American College of Surgeons, AORN and the Joint Commission: count "all sponges, sharps, and instruments" before the procedure "to establish a baseline", add items put on the field, count again before closing a cavity, before wound closure, at skin closure and at permanent relief of the scrub or circulating person; counts by two team members; a wrong count means a search and a radiograph, with the item found "before the patient leaves the OR". https://patientsafety.pa.gov/ADVISORIES/Pages/200906_39.aspx
- NHS England, Surgical Never Events taskforce report (2014): a "formal counting/ checking process at the commencement of the procedure" and "before the procedure is completed". https://www.england.nhs.uk/wp-content/uploads/2014/02/sur-nev-ev-tf-rep.pdf

## Database

- `theatre_counts`: kind baseline, added or closing; a stage only for a closing count; each number 0 to 9999; `correct` set only on a closing count; counted by and checked by two different users; added items above zero; one baseline per case (`one_baseline_count_per_case`).
- `theatre_count_resolutions`: one per count (`count_id UNIQUE`), found or a clear radiograph, a note that is not empty.
- Privacy: `theatre_counts` is in `DIRECT`; resolutions are a child of the theatre case. Anonymising replaces each resolution note with `[removed]`.

- `theatre_counts` is also indexed by patient (`idx_theatre_counts_patient`), as every patient table is. `tests.test_v57` found it missing when 0.177 was tested.

## Not built

- No count sheet of named items (each instrument tray, each swab type); the three totals only.
- No requirement to count at all: a clinic decides by starting a baseline. A setting to require counts for every case is not built.
- No barcode or RFID counting.

## Tests

`tests.test_v174` (8 tests). Run on SQLite with the nearby modules (`test_v09`, `test_v87`, `test_v156`, `test_v114`): 286 tests OK. The same modules on PostgreSQL 16: 286 tests OK.

65 deliberate breaks of the new code were tried. The first round caught 59; tests were added for resolving a count that matched, resolving after the sign out, the report's days, a case with only correct counts and a resolution without a radiograph, and on the second round 64 of 65 are caught. The one left looks for any count instead of a baseline when working out what is expected, which changes nothing: items added and closing counts are refused until a baseline exists.
