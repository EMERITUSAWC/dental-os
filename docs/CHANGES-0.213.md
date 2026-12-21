# Dental OS 0.213: the month's hospital figures as a spreadsheet

The month's hospital figures (0.211) could be printed but not copied anywhere. A records officer who sends a monthly return to the district or the health authority had to type each number again. This step adds a download.

## What it does

- A "Download as a spreadsheet" link on The month's figures page gives `hospital-figures-2026-12.csv` for the month shown.
- One figure a row: month, section (beds, emergency, theatre, medicines reconciliation, lab, imaging), figure name and value. Each value is the number the page shows, taken from the same reports. A figure with nothing to count (a share of nothing) is left blank, not written as zero.
- Every cell is a number or a fixed label. Nothing typed by staff and nothing about a person goes in the file.
- Managers, dentists and assistants can download it, as for the page. A wrong month is refused with "Give the month as 2026-12."

## Tests

`tests.test_v213` (2 tests): every figure once, each matching its report, blanks where nothing is counted, the download, who can have it, a wrong month and the link on the page.

What was run: see the pull request.
