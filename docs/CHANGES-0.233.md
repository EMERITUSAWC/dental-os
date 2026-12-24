# Dental OS 0.233: vital signs from the old system

After people, allergies, medicines, diagnoses and lab results (0.230 to 0.232), this step brings in vital signs from a FHIR bulk export or a plain file.

## What it does

- A FHIR Observation in the vital-signs category is read by its LOINC code, as the FHIR vital signs profile sets them out: blood pressure (the 85354-9 panel's systolic 8480-6 and diastolic 8462-4, or each alone), heart rate 8867-4, body temperature 8310-5 (a Fahrenheit reading is turned into Celsius), oxygen saturation 2708-6 (and the older 59408-5), and breathing rate 9279-1.
- Readings taken at the same time for the same person make one vitals record, marked "From the old system", so they show on the person's vitals as one set.
- Height, weight, head circumference and body mass index have no place on the vitals record: they are left out and counted. A reading that is not final, or was entered in error, is left out and counted.
- A reading outside what the vitals form takes (for example a pulse of 300) is listed as a line to check, and so is a reading with no date. Nothing is changed to fit.
- The same columns work as a plain CSV or Excel file named vital signs (or vitals).
- As always, the preview stores nothing and running the same export again adds nothing new.

## Source

HL7 FHIR R4, Observation vital signs profile (hl7.org/fhir/observation-vitalsigns.html, read on 21 December 2026): the LOINC code and unit for each vital sign. The limits a reading must be within are the vitals form's own since 0.92.

## Tests

`tests.test_v233` (3 tests): the observations read into a table (with Fahrenheit turned into Celsius and the older oxygen code), the import with readings at the same time joined and every left-out case, and a plain CSV of vital signs. `tests.test_v232` was changed: its heart rate observation is now a vital sign, not a resource left unread.

What was run: see the pull request.
