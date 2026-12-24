# Dental OS 0.232: lab results from the old system

The import plan (`docs/IMPORT-HEALTHOS-PLAN.md`) says lab results come in as verified history, marked as from the old system, never as new results needing review. This step does that for a FHIR bulk export and for plain files.

## What it does

- A FHIR Observation in the laboratory category becomes a result on the person's Results page, in one group titled "From the old system", with the source "Old system (move-in)". Any other observation (vital signs and so on) is counted and listed as not read.
- The test code is the LOINC code when there is one, else the first code given. The value is read from a quantity (with its unit), a text or a coded answer. The reference range is its text, else low to high. The flag is the interpretation code, as sent. The time is when it was taken, else when it was issued.
- Final stays final; amended and corrected become corrected; preliminary and cancelled are kept as they are. A result entered in error, or only registered and not yet reported, is left out and counted. A result with no value (other than a cancelled one) is left out and counted. A result with no test code is listed as a line to check.
- No task is made to review these results: they are history.
- The same columns work as a plain CSV or Excel file named lab results (or results).
- As always, the preview stores nothing and running the same export again adds nothing new.

## Not done yet

- Imaging reports (FHIR DiagnosticReport) and vital signs are counted but not read.
- Results are not joined to the clinic's own lab orders.

## Tests

`tests.test_v232` (3 tests): the observations read into a table, the import as history with every status and no review task, and a plain CSV of results.

What was run: see the pull request.
