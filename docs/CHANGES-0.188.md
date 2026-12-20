# Dental OS 0.188: making room for an urgent operation

0.187 records how urgent an operation is. When an immediate or urgent operation needs a theatre that a planned case holds, staff had to move the planned case by hand and then move the urgent one, and nothing showed that a person's operation had been pushed back for someone else. This step does both moves in one go and keeps a record of it.

## What it does

- On the Urgency page of a booked case in NCEPOD category 1 (Immediate) or 2 (Urgent), a dentist or a manager sees a Make room section. It lists the booked cases from today on that are less urgent, soonest first, with their theatre, operation, person and category.
- Picking one and giving it a new start moves that case to the new start, in its own theatre and length, and gives the urgent case that case's theatre and start, keeping the urgent case's own length. If that start has already gone, the urgent case starts now. Both moves happen, or neither does.
- An Immediate case can move an Urgent, Expedited or Elective one. An Urgent case can move an Expedited or Elective one. A case with no urgency recorded counts as Elective. Both cases must still be booked.
- The usual booking checks hold for both moves: no time that has gone, and no clash of theatre, surgeon, anaesthetist or person.
- Every move is kept: which case, for which case, the old and new start, the urgent case's category, when and by whom. The theatre list marks a moved case with "Moved for an urgent case", and its Urgency page lists the moves.
- The theatre report adds the moves made in the range, how many cases and people were moved, and how many were for each category.
- The audit trail says `theatre.make_room` with the urgent case's category, and the two `theatre.reschedule` lines, and nothing typed.

## Database

- `theatre_bumps`: one row per move. The database refuses a move of a case for itself, a blank start and a category other than immediate or urgent. The rows follow the moved case (privacy.CHILD).

## Not built

- The person whose case was moved is not sent a message. The front desk can use the usual messages.
- The new start is typed by staff; the system does not suggest the next free slot.
- No limit on how many times one case can be moved.

## Tests

`tests.test_v188` (9 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v57 tests.test_v87 tests.test_v187 tests.test_v188`, 264 tests, OK (2 skipped). `tests.test_v188` was run again alone after the last test changes: OK.
- Deliberate breaks: 39 changes to the new code, one at a time. 37 are caught. The two left change nothing a user can see: one drops this step's own clinic check on the case (the move itself still refuses another clinic's case), and one counts a case with no urgency as Expedited instead of Elective (no rule tells the two apart here).
- PostgreSQL 16: see below once run.
- The whole suite has not been run for this step yet. It has not been tried in a real browser.
