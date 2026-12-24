# Dental OS 0.230: bringing a hospital's records in from a FHIR bulk export

The move-in tool (0.48, 0.49, 0.91) reads CSV, Excel and Open Dental files. A hospital system usually gives its data out as a FHIR R4 bulk data export: one NDJSON file for each kind of record, one record on each line. This step reads that, the first of the import tools planned in `docs/IMPORT-HEALTHOS-PLAN.md`.

## What it does

- The move-in tool takes `.ndjson` or `.jsonl` files, alone or in a ZIP. Five kinds of FHIR resource are read (Patient, AllergyIntolerance, Condition, MedicationStatement, MedicationRequest); every other kind is counted and listed as not read.
- Patient: the official name (else the first), date of birth, sex, the mobile number first then another phone, email, the first address. Someone marked deceased or not active is brought in as archived. The usual matching to people already here applies, so a person already here is linked, not added twice.
- AllergyIntolerance: the substance, the reactions and "high risk of a severe reaction" when the export marks the criticality high go on the person's medical history, after anything already there, and the allergy alert follows as it does when the form is saved. An allergy already in the history is not added again.
- Condition: a diagnosis with an ICD-10 code goes on the problem list with its onset, as active or resolved (with the date it ended). A diagnosis with no ICD-10 code (for example SNOMED only) is left out and counted; one entered in error is left out and counted; one already open with the same code is linked, not added again.
- MedicationStatement and MedicationRequest: a medicine the person takes now, or whose status is unknown, goes on the medical history's medicines with its directions, after anything already there. One completed, stopped, cancelled or not taken is left out and counted; one entered in error or only drafted is left out and counted. A medicine already there is not added again.
- Allergies are never dropped quietly: an allergy with no substance, for someone not in the export, or too long to fit the history's 1000 characters is listed as a line that could not be read, and those lines come first in the list.
- The same columns can come as plain CSV or Excel files named allergies, diagnoses (or problems, conditions) or medicines (or medications), so any other system's export works too.
- As for every move-in, the preview runs the whole import and undoes it, and running the same export again adds nothing new.

## Source

HL7 FHIR R4: the bulk data export format (NDJSON, one resource per line) and the Patient, AllergyIntolerance and Condition resources. The ICD-10 code is taken only from a coding whose system is `http://hl7.org/fhir/sid/icd-10` (or the `-cm` or `-who` forms).

## Not done yet

- Encounters, observations, lab results and imaging reports are counted but not read. A medicine is kept as words on the history, not linked to the clinic's drug list.
- A diagnosis marked resolved with no end date is given the import date as its end date (the problem list needs one).
- No NHIS or Ghana Card number matching yet: those numbers are not kept on the person record in this form.
- Not tried with a real hospital's export.

## Tests

`tests.test_v230` (7 tests): the export read into tables, a broken line refused, the whole import with its preview and a second run (medicines included), someone already here, an allergy that does not fit, plain CSV files of allergies and diagnoses, and the move-in page.

What was run: see the pull request.
