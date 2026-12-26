# Dental OS 0.239: a demo pack for moving a hospital in

0.230 to 0.237 made it possible to bring a hospital's records in from a FHIR R4 bulk export. This step gives a way to show it: a made-up hospital's export and a ten-minute demo script.

## What it adds

- `tools/demo_move_in.py` writes the pack: one NDJSON file for each kind of record (Location, Practitioner, Patient, Encounter, AllergyIntolerance, Condition, MedicationStatement, Observation and DiagnosticReport) into `docs/demo-move-in/`, and with `--zip demo-hospital.zip` one ZIP to upload on the Move in page.
- The made-up hospital has two wards and five beds, three staff and six people with Ghana Card and NHIS numbers that all start with DEMO. Two people are still on a ward and land in their beds; one emergency visit has no triage level, so the preview shows something left out on purpose and counted.
- `docs/DEMO-MOVE-IN.md` is the script: what to prepare, what to show in the preview, the ward board and one person's record, and what to say when asked about other formats, bills and deposits, and pictures.
- Nothing in the app changes.

## Bills and deposits

These were the step planned next. They already come in, since 0.91, from a balances file: a positive balance is money owed and a negative one is credit held, such as a deposit (tested in `tests.test_v48`). FHIR R4 has no balance on an Account (hl7.org/fhir/R4/account.html, read 26 December 2026), so there is nothing standard to read from a FHIR export.

## Tests

`tests.test_v239` (3 tests): the files in `docs/demo-move-in/` are exactly what the tool writes, the whole pack comes in with every row accounted for, nothing to check, the expected count of each kind, the two people in their beds and their numbers kept, and running it again adds nothing; and the demo script is there.

What was run: see the pull request.
