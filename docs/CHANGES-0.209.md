# Dental OS 0.209: turnaround targets

0.208 measured how long results take. A hospital also needs to know which results are late now, against its own targets. This step lets a manager set those targets and lists the open orders already past them.

## What it does

- On the Turnaround times page, a manager sets a target in minutes from order to checked result for lab tests and for imaging exams, routine and urgent apart, from 1 minute to 7 days. No number is built in, and a blank takes a target off. The four are saved together, or none if one is wrong.
- The report gains a column, Within target: of the orders with a checked result whose priority has a target, how many were checked within it (a time on the dot is within), with the share.
- A list of the open orders already past their target (lab tests not yet checked, imaging exams not yet checked), longest over first, with the person, the test or exam, the priority, when it was ordered, the minutes open and the target. A link opens the person's lab or imaging page.
- The audit trail says `turnaround.target` with the kind, the priority and the minutes (or none).

## Database

- `turnaround_targets`: one per clinic, kind and priority; the database refuses a kind or priority outside the lists and minutes outside 1 to 10080.

## Not built

- No targets per test or exam, no message when an order goes past its target, and the times are in UTC as the database keeps them.

## Tests

`tests.test_v209` (5 tests).

What was run: see the pull request.
