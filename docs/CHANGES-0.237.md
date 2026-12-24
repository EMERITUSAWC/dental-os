# Dental OS 0.237: staff from the old system, and the clinician of each visit

Visits brought in by 0.234 named no clinician. This step brings in the hospital's staff from the FHIR export's Practitioner resources, with the people who treat patients here, and gives each visit brought in its clinician.

## What it does

- A FHIR Practitioner becomes one of the clinic's people who treat patients (the providers list), under their official name, given names first. A prefix such as "Dr" is not added. A practitioner marked not active in the old system comes in not active, so old visits can still name them but they are not offered for new work. Someone already here with the same name (whatever the case) is used, not added twice.
- A visit's clinician is the participant with the type ATND (attender), else PPRF (primary performer), else the first practitioner listed on the Encounter.
- A plain visits file can name the clinician in a column called clinician, doctor, consultant, attending, provider or practitioner, by the old system's number or by name. A name that is not found here leaves the visit with no clinician.
- A plain providers file may now have an "active" column: false, 0, no or inactive brings that person in not active.
- The FHIR file is shown in the preview as "staff".

## Not in this version

- Roles (PractitionerRole), specialties, registration numbers and sign-in accounts are not brought in. Staff who should sign in still need an account made on the team page.
- Only one clinician is kept for a visit.

## Sources

HL7 FHIR R4 Practitioner (name, active) and Encounter.participant (type, individual), with the v3 ParticipationType codes ATND (attender) and PPRF (primary performer), read on 24 December 2026 with the Encounter pages used for 0.234.

## Tests

`tests.test_v237` (3 tests): the practitioners and each visit's clinician read into tables, the import with the attender chosen over the primary performer, a practitioner not active brought in not active, and a visit with no clinician, and a plain visits file naming the clinician by name. `tests.test_v234` was changed for the new clinician column.

What was run: see the pull request.
