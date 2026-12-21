# Dental OS 0.215: maternity and children's readings on the hospital at a glance

The hospital at a glance (0.205) showed beds, the emergency department, theatre and the ward boards, but nothing from the labour ward, the maternity score or the children's readings. Whoever runs the hospital on the day had to open three more boards to see them.

## What it does

- A Maternity card: how many women are in labour and how many of them have an alert on the labour board (0.143), and how many women have a maternity early warning score to act on from the last 24 hours, with how many of them are prompted to see a clinician (0.141). It links to the labour board and the maternity score board.
- A Children's readings card: how many children here have readings and how many flagged sets still need a response (0.191). It links to the children's board.
- Every number is counted from the board that owns it, with the same rules. Nothing is stored and no rule is added.

## Tests

`tests.test_v215` (4 tests): each number from its board, none, a real maternity score counted for its own clinic only, and the cards on the page.

What was run: see the pull request.
