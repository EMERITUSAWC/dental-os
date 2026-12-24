# Dental OS 0.223: transfer requests between wards

Until now a person could only be moved straight into a free bed on another ward by whoever was at the board. In a hospital the sending ward asks, and the receiving ward decides when it has a bed and staff. This step adds that request.

## What it does

- On the ward board, each person in a bed has "Ask for a transfer": pick the ward and a reason from a fixed list (needs a higher level of care, ready for a lower level of care, needs a specialty ward, needs isolation, to free a bed on this ward, another reason).
- A new "Transfer requests" section lists every request still waiting, oldest first, with where from, where to, the reason and how many minutes it has waited.
- The receiving ward moves the person by picking one of its free beds. This is the ordinary bed move, so bed charges, the activity log, a bed waiting to be cleaned (0.222) and the HL7 transfer message (0.221) all work as for any move. It can also decline, with a reason from a fixed list (no bed free, not suitable for this ward, not enough staff, another reason), and anyone clinical can cancel the request.
- A person has one open request at a time (the database refuses a second), and a waiting request closes by itself when the visit ends.
- Only clinical staff can ask, move, decline or cancel. Only fixed choices are kept and logged, never words typed by anyone. The request is part of the person's record for a copy or anonymising.

## Not done yet

- A request for someone waiting for a bed is possible in the service but not offered on the board yet.
- A report of how long transfers wait and how often they are declined.

## Tests

`tests.test_v223` (10 tests): asking and moving, a person with no bed yet, every refusal when asking and when moving (including a bed waiting to be cleaned), declining and cancelling, a visit ending, the database's one-open rule, the list for a visit, and the board in English and French.

What was run: see the pull request.
