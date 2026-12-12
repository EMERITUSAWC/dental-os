# Changes in 0.86: emergency department depth

Since 0.80 an emergency visit has had a Manchester triage level (1 to 5), and 0.82 put people in beds. What was missing is the emergency department as a place
with a clock: who is waiting, who has waited too long for their level, when a clinician first saw them, what was decided, and how the department performed.
This is the seventh step from a dental clinic towards a hospital. It builds on visit types (0.80) and does not change how other visit types work.

## What a clinic can do

- **Register an arrival** (clinical staff, not front desk), from the person's new Emergency tab: triage level 1 to 5, how they arrived (walked in,
  ambulance, brought by police, sent by another clinic or doctor, other), a short complaint, and optionally the clinician in charge. This makes the
  emergency visit and its emergency record together.
- **Change the triage level** while the person is here, with a reason from a fixed list (got worse, got better, new information, the first level was
  wrong). Every change keeps the old level, the new level, the reason, who and when.
- **Record that a clinician has seen the person**, with the clinician and the time (the time defaults to now). This can be done once. The first is kept.
- **Record the decision** (go home, admit, refer on, transfer). It can only come after the person was seen, and not before that time. While the person is
  still here the decision can be changed.
- **See the board**, on the new Emergency department page: those waiting to be seen come first (most urgent, then longest wait), then those already seen.
  Each row shows minutes waited, the target for the level, a bed and ward if there is one, and an "Over target" badge.
- **See the waiting time report** for a range of up to one year (both dates included, by the day the person arrived).

## Targets and figures

- The target to be seen by a clinician, by level: 1 immediate (0 minutes), 2 within 10, 3 within 60, 4 within 120, 5 within 240.
- On the board, a person who has not been seen is "over target" when the minutes waited are more than the target for their **current** level.
- The report counts each person at the level they **arrived with** (the first level, before any change) and judges them against that level's target.
- The report gives: arrivals, arrivals by level and by way of arriving, people seen, median wait and the wait that nine in ten were within (nearest rank),
  the share seen within target, visits finished, median stay, the share finished within four hours, people who left without being seen (as a share of
  arrivals) and people admitted (as a share of finished visits).

## Rules the code keeps

- Only an emergency visit that is going on can be changed here. Another clinic's visits are never found.
- A person a clinician has seen cannot be marked "left without being seen". The visit-finishing rule from 0.80 now refuses it.
- The database refuses a bad way of arriving, a bad decision, a decision without a time that the person was seen, a decision time before the seen time,
  and a level change that does not change the level.
- Emergency visits made before 0.86 have no emergency record. One is made, with the way of arriving "Not recorded", the first time something is recorded
  for the visit. In the report they count as "Not recorded".
- Audit trail: `ed.register`, `ed.retriage`, `ed.seen`, `ed.decide`. They say what happened (levels and codes), never words typed by anyone.
- Front desk staff cannot open any emergency page or use any action.

## Privacy and records

- `ed_episodes` is part of the full copy of a person's record (`privacy.DIRECT`). `ed_triage_changes` follows it as a child table (`privacy.CHILD`).
- Merging two people moves their emergency records with them (the merge code finds patient tables from the schema).
- The complaint typed at registration is stored on the visit, as for other visits, and is cleared when a person is anonymised like any visit reason.

## Not in this version

- No arrival by named ambulance service, no pre-alert, no handover record, no police or safeguarding flags.
- No clinical triage questions, early-warning scores or vital signs at triage. The level is chosen by the person registering.
- No second contact times (senior review, specialist review, results back, bed request), only the first clinician contact and the decision.
- No four-hour clock that pauses, no breach reasons, no national return in any country's format.
- Targets are the Manchester ones above and cannot be changed per clinic.
- The report is not split by clinician, shift or day of the week, and has no chart.
- Tests: `tests/test_v86.py`.
