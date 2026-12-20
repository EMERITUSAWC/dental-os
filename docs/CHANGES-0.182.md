# Dental OS 0.182: the WHO Surgical Safety Checklist questions

Since 0.87 the theatre steps record when the sign in, time out and sign out checks were done, by whom, in order. They did not record the questions themselves. This step adds the questions of the WHO Surgical Safety Checklist, so the record shows what was checked, and the system stops a step that is not safe to take.

## What it does

- A checklist page for each case (`/theatre/case/<id>/checklist`), linked beside the step buttons on the theatre list and on the person's theatre page.
- The questions, as on the WHO checklist (2009):
  - Sign in: identity, site, procedure and consent confirmed with the person; site marked (or not applicable); anaesthesia machine and medication check complete; pulse oximeter on the person and working; known allergy; difficult airway or aspiration risk; risk of more than 500 ml blood loss (7 ml/kg in children).
  - Time out: all team members introduced by name and role; name, procedure and incision site confirmed; antibiotic prophylaxis given within the last 60 minutes (or not applicable); the surgeon, the anaesthetist and the nursing team have said what they expect; essential imaging displayed (or not applicable).
  - Sign out: name of the procedure confirmed; instrument, sponge and needle counts complete (or not applicable); specimen labelled (or not applicable); equipment problems to be addressed; key concerns for recovery said by the team.
- Answering a part does its step, in one go, at the time given or now. The order of steps is the same as before.
- A question that must be confirmed refuses a no or a not applicable: "Stop: one of the checks is not confirmed. Put it right before going on." The yes or no questions (allergy, airway, blood loss, equipment) are kept as answered.
- When the antibiotic was given, its time is asked, and it must be within the 60 minutes before the time out and not after it.
- At the sign out, when surgical counts (0.180) were started, they must be correct or resolved and the counts answer must be yes. When none were started on the system, yes or not applicable are taken.
- Each part is answered once per case.
- The steps can still be done with the plain buttons, as before. The theatre report shows, for each step done in the range, how many had the questions answered.
- The audit trail says `theatre.checklist_sign_in`, `theatre.checklist_time_out` or `theatre.checklist_sign_out`, with no answers.

## Sources

- WHO Surgical Safety Checklist (2009), items as listed in the checklist's article on Wikipedia (the WHO PDF and the WHO guidelines on the National Library of Medicine site could not be opened from here). https://en.wikipedia.org/wiki/WHO_Surgical_Safety_Checklist

## Database

- `theatre_checklists`: one row per case and phase (`UNIQUE (case_id, phase)`); an antibiotic time only for the time out.
- `theatre_checklist_answers`: one answer per question (`UNIQUE (checklist_id, question)`), yes, no or not applicable.
- Privacy: `theatre_checklists` is in `DIRECT`, the answers are its child.

## Not built

- The checklist cannot yet be required for every case; the plain step buttons still work. A clinic setting to require it is not built.
- The local additions many hospitals make to the WHO list (for example, venous thromboembolism prophylaxis or warming) are not in it.
- The anaesthetic record's own equipment check (0.162) and this sign in question are separate.

## Tests

`tests.test_v182` (9 tests).

What was run:

- SQLite: `tests.test_v09 tests.test_v57 tests.test_v87 tests.test_v162 tests.test_v180 tests.test_v181 tests.test_v182`, 290 tests, OK (2 skipped).
- PostgreSQL 16: the same modules, 290 tests, OK (6 skipped).
- Deliberate breaks: 41 changes to the new code, one at a time. 39 are caught. The two that survive change nothing a user can see: a case id given as True or False is still refused by the theatre step itself, and the counts gate at the sign out is also checked by the theatre step (0.180), with the same words.
- The whole suite was not run for this step, and it has not been tried in a real browser.
