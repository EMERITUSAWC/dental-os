# Dental OS 0.245: a dental clinic does not see the hospital pages

A dentist opening a patient used to see every hospital tab: wards, emergency, theatre, maternity, HIV care and the rest. A dental clinic now sees only what a dental clinic uses, and a hospital still sees everything.

## What it adds

- A manager says under Settings, Kind of clinic, whether the clinic is a dental clinic or a hospital.
- A dental clinic does not see the hospital links in the main menu (wards, pharmacy, lab tests, imaging orders, the emergency department, theatre, specialty clinics, disease registers, nursing and hospital billing) or on a patient's tabs (bed charges, lab tests, imaging orders, emergency, problems, specialty clinics, hospital charges, theatre, nursing, ward medicines, discharge, pregnancy, family planning, child welfare, TB, malaria, immunisations, death, blood, sickle cell, HIV care and cervical screening).
- The manager of a dental clinic can tick "Show the hospital pages anyway", for example for a dental hospital.
- A clinic that has never chosen sees every page, as before, so nothing goes missing on an update.
- `flask create-clinic --kind dental` (or `--kind hospital`) sets the kind when a clinic is made. Left out, the manager chooses later.
- Hiding removes links only. No record is deleted or locked, a page reached by its address still opens for the same people as before, and the permission checks are unchanged. Switching the pages on again shows every record that was made.
- The activity log records the change as `clinic.kind` with the kind and whether the hospital pages are on.

## Not built

- The choice does not yet change the dashboard (it already shows ward buttons only when the clinic has wards), the reports list or the help pages.

## Tests

`tests.test_v245` (4 tests). What was run: see the pull request.
