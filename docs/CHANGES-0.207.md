# Dental OS 0.207: turnaround times for lab tests and imaging exams

How long results take is one of the first questions a hospital is asked, by its doctors and by anyone who inspects it. The lab (0.84) and imaging (0.85) orders already kept the time of each step. This step measures the time between them. It stores nothing.

## What it does

- A new page, Turnaround times (`/labtests/turnaround`, linked from the lab worklist and the imaging worklist), for the orders placed in a range of up to a year.
- Lab tests: order to specimen, specimen to result, result to check, and order to checked result. Imaging exams: order to exam, exam to report, report to check, and order to checked report.
- For each test or exam (by its name as it was when ordered), and for all of them, split into routine and urgent: the orders, the cancelled ones, those with a checked result, and for each step the median minutes and the time nine in ten were done within (the 90th centile, by the nearest-rank method). Only the orders that reached a step count for it, and cancelled orders count for none.
- The steps' times are kept by the database in UTC, so the dates are in UTC too, and the page says so.

## Not built

- No targets for turnaround set by the clinic, no list of the orders past a target, no figures by ward or by who ordered, and the times are not yet in the clinic's own time zone.

## Tests

`tests.test_v207` (6 tests).

What was run: see the pull request.
