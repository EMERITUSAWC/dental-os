# Import tools for Aukhenz HealthOS: the plan (FHIR bulk export of people, allergies and diagnoses built in 0.230, medicines 0.230, lab results 0.232, vital signs 0.233, visits and current ward stays 0.234, imaging reports 0.235, wards and beds 0.236, staff 0.237, claims waiting for payment 0.240, insurance covers 0.241 and their terms 0.242, appointments 0.243; the rest not built)

Dental OS 0.91 can move a dental clinic in. A hospital moving to Aukhenz HealthOS brings far more. This is the plan; nothing here is built yet.

## Reuse what 0.91 has

The same run: upload, preview that is the real run undone, every row accounted for, error report, duplicate check against records already
here, file fingerprint in the activity log, file deleted at the end, links kept so the same files can be brought in again.

## What a hospital brings, in order

1. People: the master patient index, with hospital numbers, Ghana Card and NHIS numbers kept as identifiers, not merged by name alone.
2. Staff, wards, beds, theatres and clinics, so later records have somewhere to land.
3. Visits: outpatient, day case, inpatient stays with admission and discharge times, emergency arrivals with triage levels.
4. Clinical history: diagnoses (ICD-10), allergies, medicines, vital signs, lab results with reference limits, imaging reports.
5. Money: open invoices and balances, NHIS claims still open, deposits.

## Sources to read

- HL7 v2 message archives (ADT, ORU, ORM): Dental OS already reads v2.3 to v2.8 (0.76 to 0.79), so this is mostly batch reading.
- FHIR R4 bulk export (NDJSON): Patient, Encounter, Condition, AllergyIntolerance, MedicationStatement, Observation, DiagnosticReport.
- CSV and Excel exports from local Ghanaian hospital systems, with the 0.91 column matching.
- Lightwave and other systems used in Ghana's public hospitals: only once a clinic gives us a real export layout to match.

## Rules to add

- Lab results and imaging reports come in as verified history, marked as from the old system, never as new results needing review.
- Allergies are never dropped: a row that cannot be read is listed first in the error report.
- An NHIS or Ghana Card number that matches a record already here links to it; a clash (same number, different name) is listed, never joined.
- Admitted people still in a bed on the move date are brought in as current stays and placed in their bed.

## Before building

- Tell's list of the 21 HealthOS modules, so the order above fits it.
- A sample export from a real pilot hospital, with names and numbers replaced, to test against.
