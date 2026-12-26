# Dental OS 0.234: visits and ward stays from the old system

After people, allergies, medicines, diagnoses, lab results and vital signs (0.230 to 0.233), this step brings in visits from a FHIR bulk export (Encounter) or a plain file, and puts a person who is still on a ward in the old system into their bed here.

## What it does

- A FHIR Encounter is read by its class: AMB, VR, HH and FLD become outpatient visits; EMER an emergency visit; IMP, ACUTE and NONAC an inpatient stay; SS and OBSENC a day case. PRENC (pre-admission) is a visit still to come and is left out. A plain file may use the words instead (outpatient, day case, inpatient, emergency and the common others).
- A finished visit comes in as history: when it started and ended, the reason, and the ward and bed as words. The outcome is read from the discharge disposition: home and alternative home are home; another care facility, hospice, long-term care, psychiatric hospital, rehabilitation and nursing facility are transferred; left against advice; expired is died. Where the old system gave no outcome, the visit is marked home and its note says the outcome was not given there.
- A finished visit brings in no bed stay, so nothing is charged for it here.
- A person still on a ward or in a day unit (an inpatient or day case encounter that is in progress, arrived, triaged or on leave) comes in as here now. The ward and bed are taken from the location they are in now (FHIR Location resources in the export give the bed's ward through partOf). When a ward and a bed with the same names are set up here, in use, free and not waiting to be cleaned, the person is put in that bed. The bed stay starts at the move, so the nights before it stay on the old system's bill. Otherwise the person comes in with no bed, and the preview says how many to give a bed on the ward board.
- An outpatient or emergency visit still open in the old system is listed to finish there or register here by hand. A person who already has a visit open here of the same kind is listed and not given a second one.
- An emergency visit needs a triage level from 1 to 5 here. FHIR has no standard place for a Manchester triage level, so emergency visits from a FHIR export are left out and counted; a plain file with a triage column brings them in.
- Nothing is sent to other systems for visits brought in: no webhook and no HL7 admit, transfer or discharge message.
- Cancelled visits and those entered in error are left out and counted. A visit with no start date, one that ends before it starts, a finished one with no end time and one whose kind is not known are listed as lines to check.
- As always, the preview stores nothing and running the same export again adds nothing new.

## Not in this version

- Times are read as written. A FHIR time with an offset from UTC is not moved into the clinic's time zone (the same as lab results and vital signs since 0.232).
- No visit history before the move is charged, and no NHIS attendance code is read.
- Wards and beds are not created from the export: they must be set up here first, with the same names.
- Diagnoses, results and notes are not linked to the visit they came from.

## Sources

HL7 FHIR R4 Encounter (hl7.org/fhir/R4/encounter.html): status, class, period, location with its status and physical type, and hospitalization's discharge disposition. HL7 terminology, v3 ActEncounterCode value set (terminology.hl7.org, version 5.3.0) and the discharge-disposition code system (version 5.5.0), read on 24 December 2026.

## Tests

`tests.test_v234` (15 tests): the encounters read into a table with the ward taken from the bed's partOf, finished visits as history with each outcome and every left-out and listed case, a person on a ward put in the bed of the same name with the stay starting at the move, a taken bed and a bed waiting to be cleaned not given, another clinic's bed not used, a person with a visit already open here, the same export run twice, a preview that stores nothing, no webhook or HL7 message for a visit brought in, a plain CSV with a triage level and an outcome, an unknown status left out, a place with no type taken as the ward, admitted kept only as an emergency outcome, and a closed ward or bed not used. `tests.test_v230` now uses a Procedure as the resource that is not read, because an Encounter is read now.

What was run: see the pull request.
