# Dental OS 0.235: imaging reports from the old system

After visits and ward stays (0.234), this step brings in imaging reports from a FHIR bulk export (DiagnosticReport) or a plain file, as history on the person's imaging page.

## What it does

- A FHIR DiagnosticReport is an imaging report when its category is one of the imaging sections of the HL7 diagnostic service section codes (v2-0074): RX and XRC (radiograph), CT, NMR (magnetic resonance), RUS, OUS, VUS and CUS (ultrasound), and RAD, IMG and NMS (radiology, imaging and nuclear medicine, kept as "other"). Any other DiagnosticReport, such as a laboratory one, is counted as not read, because its results come in from the Observations (0.232).
- The report's words are its conclusion and any plain text attached to it (presentedForm with text/plain). A report with no words is listed as a line to check.
- A final report comes in as final; an amended, corrected or appended one as corrected. A report not yet final is left out and counted, and so is one cancelled or entered in error.
- Each report is kept in a new table, `old_imaging_reports`, and shown on the person's imaging page under "Reports from the old system". There is no order, no charge and no review step, so the imaging worklist and the person's account do not change.
- A report longer than 20,000 characters is kept to that length and ends by saying the rest is in the old system.
- The same columns work as a plain CSV or Excel file named imaging or radiology, with the modality in words (X-ray, OPG, CBCT, CT, MRI, ultrasound; anything else is kept as other).
- The new table is listed with the person's data for export (`privacy.DIRECT`). Anonymising keeps the reports, as it keeps imaging findings made here.
- As always, the preview stores nothing and running the same export again adds nothing new.

## Not in this version

- Pictures (ImagingStudy, DICOM) are not brought in; only the words of the report.
- A PDF report attached to a DiagnosticReport is not read.
- A report is not linked to the visit or the order it came from.

## Sources

HL7 FHIR R4 DiagnosticReport (category, code, status, effective, conclusion, presentedForm). HL7 terminology, v2-0074 diagnostic service section codes (terminology.hl7.org, version 5.3.0), read on 24 December 2026.

## Tests

`tests.test_v235` (8 tests): the reports read into a table (with the attached text and the laboratory reports counted), the import with every left-out and listed case and no order or charge, a preview that stores nothing, a long report cut and saying so, a plain CSV with modalities in words, the reports shown on the imaging page and listed for export, another clinic seeing none, and report words shown as text and not as HTML.

What was run: see the pull request.
