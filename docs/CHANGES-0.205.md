# Dental OS 0.205: the hospital at a glance

Each part of the hospital already has its own board. Whoever runs the hospital on the day had to open eight of them to know where things stand. This step puts their numbers on one page, each linked to the board where the work is done. It is also the page to show first in a demonstration.

## What it does

- A new page, Hospital at a glance (`/hospital/now`, linked from the ward board), with one card for each of:
  - Beds: beds taken and free in the wards in use, and inpatients still waiting for a bed (0.81).
  - Emergency department: who is here, who is waiting to be seen, those past the clinic's target for their triage level, and those here more than four hours (0.86, 0.107).
  - Theatre today: cases booked, in theatre, done and cancelled, and those not started on time (0.87).
  - Going home: inpatients expected to go home today, those ready to leave, and those past their expected day (0.190).
  - Critical lab results: open, and past the clinic's time to pass them on (0.202).
  - Medicines reconciliation: inpatients without a finished list, and lists due (0.203).
  - Antibiotics on the ward: on the round, and reviews due (0.200).
  - Isolation: people in a bed with an infection alert, and those in a room that does not suit the precautions (0.193).
- Every number is counted from what that board returns, so the page can never disagree with the board. It stores nothing and changes nothing. Clinical staff only.

## Not built

- No numbers over time on this page (the reports on each board have them), no refresh by itself, no figures by ward, and no alert sent when a number goes up.

## Tests

`tests.test_v205` (3 tests).

What was run: see the pull request.
