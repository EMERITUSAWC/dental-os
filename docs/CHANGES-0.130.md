# Changes in 0.130: emergency department depth, step two

Version 0.86 gave the emergency department a board, re-triage, the first clinician contact, the decision and a waiting time report. Four things
were missing: the Manchester targets could not be changed per clinic, there was no time for a senior review or a bed request, and a stay of
more than four hours could not be explained. This version adds them.

## What a clinic can do

- **Set its own waiting targets** (managers). On the new Waiting targets page, linked from the emergency department board, give the longest
  wait to see a clinician, in minutes, for each of the five triage levels (0 to 1440). A less urgent level cannot have a shorter target than a
  more urgent one. Until a clinic saves its own, the Manchester Triage targets are used (0, 10, 60, 120 and 240 minutes). A manager can go
  back to the Manchester targets with one button. The board and the waiting time report both use the clinic's targets, and the report shows them.
- **Record a senior review** (clinical staff). Once the person has been seen, name the senior clinician. The time defaults to now and can be set
  earlier, but not before the person was seen. Recorded once: the first is kept.
- **Record a bed request** (clinical staff). Once the decision is to admit. Not before the decision, recorded once. After a bed has been
  requested the decision can no longer be changed away from admit.
- **Give a reason for a long stay** (clinical staff). For a finished emergency stay of more than four hours (exactly four hours needs none),
  pick a reason from a fixed list: waiting for a bed, waiting for a specialist review, waiting for test results, the department very busy,
  delay caused by the person or their family, another reason. It can be changed, and each change is logged with its code. It is given from the
  person's emergency page, where such stays are marked.
- **See it.** The board shows the senior review time, the bed request time and an "Over four hours" badge for anyone who has been here longer than
  four hours, with a count. The person's emergency page shows the same, with the stay length. The waiting time report adds the number of stays over
  four hours, how many have a reason and how many do not, the count for each reason, the number of senior reviews with the median minutes from
  arrival, and the number of bed requests with the median minutes from the decision to admit.

## Rules the code and the database keep

- A target is a whole number from 0 to 1440, every level needs one, and the levels cannot get shorter as they get less urgent. A refused save
  changes nothing and writes no audit line.
- A senior review needs a clinician in this clinic, the person already seen, and a time that is not in the future and not before they were
  seen. A bed request needs the decision to admit and a time not before that decision. Each is recorded once.
- The database refuses a target outside level 1 to 5 or 0 to 1440, a second target for one level in one clinic, a second milestone row for one
  visit, a reason that is not on the list, a reason with no time recorded, and a senior review time with no clinician.
- The activity log says what happened (`ed.targets` with the five numbers, `ed.targets_reset`, `ed.senior`, `ed.bed`, `ed.breach` with the
  reason code) and never anything typed.
- The milestones table has no patient column. It is found through the visit, so it is part of the person's record copy and of a merge
  (`privacy.CHILD`). The targets table holds nothing about any patient (`privacy.NOT_RECORDS`).
- An emergency visit made before 0.86 (no episode row) can still be given a reason for a long stay.

## Not in this version

- The reasons are a fixed list with no typed words. A clinic cannot add its own.
- No pausing of the four hour clock, and no clock that stops for a reason (for example waiting for the person's family).
- The senior review is one time and one clinician. No grade (registrar, consultant) is kept, and there is no second review.
- A bed request does not reserve a bed. Admitting and choosing the bed are still done with Admit on the visit (0.81).
- The 4 hour figure is still counted from arrival to the end of the visit.

Tests: `tests/test_v130.py`. French is in `i18n_fr_staff83.py`; two older French lines in `i18n_fr_staff47.py` changed because the board and report
no longer say the target is always the Manchester one.

## What was checked

- Tests: 95 in `tests/test_v130.py`.
- The whole suite was run once, on the top of the stack (0.135, which holds 0.130 to 0.135 on top of main at 0.115). SQLite: 113 modules, 2,951 tests, all passed. PostgreSQL 16: 113 modules, 2,951 tests, all passed except `tests.test_v14` (the case-blind user names need ICU, which this PostgreSQL build does not have; the known expected failure).
- Break tests: the new code was broken on purpose in 59 places (service rules, SQL, access decorators, templates). 57 were caught by a test. Two were not, and neither can change behaviour: one removed a status check that is already true while the visit is still in (`ended_at` is empty then), and one removed a clinic filter from a join on a visit id, which is unique across clinics. Four breaks in the screens first got through; a test was added for each (the senior review form shown again after a review, the "Over four hours" badge on the board, the reason form on the person's page, the median in its own report row), and a fifth for a stay of exactly four hours.
- Not checked: the new screens have not been looked at in a real browser; the Manchester target defaults and the list of reasons have not been read by a clinician.

