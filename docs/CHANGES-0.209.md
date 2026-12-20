# Dental OS 0.209: more on the hospital at a glance, and a way to reach it

The hospital at a glance (0.204) did not show last night's bed occupancy (0.203) or the results past their turnaround target (0.208, built after it), and it could only be reached from the ward board. This step adds both to it and puts a button on the home page.

## What it does

- The Beds card says what share of the beds were occupied at midnight last night, counted as the bed occupancy report counts (left out when there are no beds to count).
- A new card, Turnaround times: how many open lab tests and imaging exams are past the clinic's target, or that no target is set. It links to the turnaround page.
- The home page shows a "Hospital at a glance" button to managers, dentists and assistants when the clinic has at least one ward. A dental clinic with no wards sees no change.
- Every number is still counted by the board or report that owns it. Nothing is stored.

## Tests

`tests.test_v209` (3 tests).

What was run: see the pull request.
