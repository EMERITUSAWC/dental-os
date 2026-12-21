# Dental OS 0.218: the clinic's own late-start limit in theatre

Since 0.87 a theatre start has counted as late when it began more than 15 minutes after the planned time, for every clinic. Hospitals set this differently, so this step makes it the clinic's choice.

## What it does

- On Set up theatres, a manager can set the late-start limit in whole minutes from 1 to 120. Left blank, it stays 15.
- The theatre list (a booked case past its time), the theatre report (late starts and the on-time share) and session use (a late start and an early finish) all use the clinic's limit, and their explanations on screen say the number in use.
- Each change is in the activity log with the new number. Nothing about a person is involved.

## Tests

`tests.test_v218` (5 tests): setting, refusing and clearing the limit, another clinic keeping 15, and the list, the report and session use following it, and the set-up page and the words on each page.

What was run: see the pull request.
