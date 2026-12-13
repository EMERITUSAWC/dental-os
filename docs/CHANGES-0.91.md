# Changes in 0.91: import tools

Moving in from another system was built in 0.48 and 0.49: a ZIP of CSV files from Open Dental, Dentrix or a spreadsheet, a preview
that is the real run undone, re-runs that skip what is already here, and consent never brought across. 0.91 fills the gaps a clinic
meets when it really moves.

## What a clinic can do

- Upload an Excel workbook (.xlsx). Each sheet is read as one file and recognised from its name, as CSV files are. Cells formatted as
  dates become dates, including custom formats such as dd/mm/yyyy and workbooks that count from 1904. A workbook can also sit in the ZIP
  beside CSV files.
- Upload a copy of Open Dental's own database: a mysqldump `.sql` file, a `.sql.gz`, or a `.sql` in a ZIP. The ten tables that 0.48 reads
  (patient, provider, procedurecode, procedurelog, appointment, operatory, payment, adjustment, recall, commlog) are taken from it
  directly, so nobody has to export table by table. Every other table in the copy is passed over.
- See every row accounted for. For each kind of record the preview and the finished page show: rows read, new, already here, matched to a
  record already here, left out (with the reason), could not be read, and not accounted for, which should always be 0. Files that were not
  read at all are listed with their number of rows.
- Download the error report: a CSV with one line per row that could not be read (file, line number, kind, reason). It never holds the
  row itself. The first 2,000 lines are kept; the total is always counted.
- Not double people who are already here. A patient in the file with the same first name, last name and date of birth as one active
  record already in the clinic, and no different phone, is linked to that record: their treatment, appointments and payments go on it,
  and an allergy or medical alert from the old system is added if it is new. Nothing else on the record is changed.
- See possible duplicates. A new patient with the same name and date of birth but another phone, or the same phone and first name, is
  brought in as a new record and counted on the page, with a link to the duplicate list in the merge tool. Two rows in the file for one
  person, or two records already here that both match, are never joined automatically: the merge tool decides.
- See who ran each import on the list of earlier uploads and on the finished page.

## The uploaded file

- Its SHA-256 and size are kept with the run and written to the activity log at upload (`migrate.upload`).
- It is checked against that fingerprint before every preview and import. If it has changed, the run is refused.
- It is never changed. It is deleted when the import is done or cancelled, as before, because the clinic does not need a second copy of
  patient records once they are in (Act 843, section 24 on not keeping records longer than needed).
- The import is logged as `migrate.import` against the run, with the counts only. A cancel is logged as `migrate.cancel`.

## Rules the code keeps

- No new library. Excel is read with the standard library's ZIP and XML readers; a part that declares a DOCTYPE or an entity is refused.
- The database copy is read token by token. A statement that does not end, or a value outside a row, stops the upload with a plain message.
  Text inside a string, such as a log line that looks like an INSERT, is never read as a statement.
- The unpacked size limit (three times 100 MB) covers ZIP members, workbook parts and a `.sql.gz`.
- Matching only looks at active records of the same clinic.
- The count is checked in tests for every sample file, including a deliberately messy one.

## Ghana's Data Protection Act, 2012 (Act 843)

Checked against the Act's text on GhaLII on 13 December 2026. What the import does, not legal advice:

- Section 19, minimality: only the columns the clinic's records need are read; card details and consent are never brought across.
- Section 24, retention: the uploaded file is deleted when the run ends; the error report holds line numbers, not patient details.
- Section 28, security measures: managers only, the file's fingerprint is checked, every upload, import and cancel is in the activity log.
- Section 37, health data: processed by the clinic for its own patients' care, as before.
- Consent to messages and offers is never imported: patients agree again here.

## Not in this version

- A live connection to Open Dental's database server, or to its cloud API. The copy is read from a file.
- Dentrix's own database (it is not MySQL); Dentrix clinics still export CSV or Excel.
- Old Excel files (.xls) and OpenDocument spreadsheets (.ods). Save them as .xlsx or CSV first.
- Images and documents from the old system.
- Import tools for the hospital side (Aukhenz HealthOS): planned in `docs/IMPORT-HEALTHOS-PLAN.md`, not built.
- Tests: `tests/test_v91.py`.
