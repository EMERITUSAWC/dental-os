# Dental OS 0.179: the theatre team for a case

A case names its surgeon and, if any, its anaesthetist (0.87). The rest of the team in the room were not recorded, though the WHO checklist's time out asks that all team members are introduced by name and role (0.176), and the surgical counts (0.174) are done by two of them. This step records the rest of the team.

## What it does

- A Theatre team page for each case (`/theatre/case/<id>/team`), linked beside Checklist on the theatre list and on the person's theatre page. Clinical staff only.
- While the person is in theatre, a member of the clinical staff is added in one role: scrub practitioner, circulating practitioner, anaesthetic practitioner, surgical assistant, recovery practitioner, or student or observer, from a time (now when left blank). The time cannot be before the person was brought in, or in the future.
- When they leave, the time is recorded. Nobody can leave before they joined.
- A person is on a case once. While they have not left one case that is still in theatre, they cannot be added to another.
- The theatre report adds, for cases whose person was brought in during the range, each member of staff's cases, minutes and roles. Minutes run to when they left, or to when the person left the theatre.
- The audit trail says `theatre.team_add` and `theatre.team_leave`, with the role, and nothing typed.

## Sources

- The WHO Surgical Safety Checklist's time out (all team members introduced by name and role), as in 0.176.
- No minimum team is enforced. Published standards differ: for example, the New Zealand Nurses Organisation's perioperative college asks for one instrument nurse and two others during a general anaesthetic, with two nurses for the counts, but its document gives no date. A clinic's own rule is for a later step.

## Database

- `theatre_team`: case, member of staff, role, joined and left times. `UNIQUE (case_id, user_id)`; left not before joined; the role from the list.
- Privacy: the rows are staff, not patient data. They follow the case (`privacy.CHILD`, by `case_id`).

## Not built

- No minimum team or required roles per clinic or operation, and no warning for a case with no scrub practitioner.
- A role cannot be changed once recorded, and a person who leaves cannot rejoin the same case.
- Staff from outside the clinic (a visiting surgeon's assistant) need a user account first.

## Tests

`tests.test_v179` (7 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v57 tests.test_v87 tests.test_v178 tests.test_v179`, 267 tests, OK (2 skipped).
- Deliberate breaks: 37 changes to the new code, one at a time. All 37 are caught.
- PostgreSQL 16: the same nearby run (tests.test_v09, test_v57, test_v87, test_v179 and the neighbours) ran 267 tests, OK (6 skipped). The whole suite has not been run for this step yet. It has not been tried in a real browser.
