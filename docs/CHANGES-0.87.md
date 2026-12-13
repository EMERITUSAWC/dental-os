# Changes in 0.87: theatre

Visit types (0.80), wards and beds (0.81), pharmacy (0.83), lab tests (0.84), imaging orders (0.85) and the emergency department (0.86) are in. A hospital
also runs operating theatres: a room, a surgeon, a time slot, and a safety routine that has to be done in order. This is the eighth step from a dental clinic
towards a hospital. It does not change how any earlier visit type or screen works, apart from one guard on finishing a visit (below).

## What a clinic can do

- **Set up theatres** (managers only): add a theatre, rename it, take it out of use or put it back. A theatre name is used once in the clinic (case does
  not matter). A theatre with a case that is not yet done or cancelled cannot be taken out of use.
- **Book a case** (clinical staff, not front desk), from the person's new Theatre tab: the theatre, the procedure (up to 120 characters), how urgent it is
  (elective, urgent, emergency), the surgeon, an optional anaesthetist, the planned start (as 2026-12-31 14:30) and the planned length (5 to 720 minutes).
- **Move a case** while it is still booked: another theatre, time or length. The same clash rules apply.
- **Take the case through its seven steps**, one button at a time, each with its time (blank means now): bring the person in, sign in check, time out check,
  start the operation, end the operation, sign out check, person out. The status follows: booked, in theatre, operating, operation finished, done.
- **Cancel a case** that has not started, with a reason from a list (person unwell, person did not come, no bed, theatre not available, surgeon not
  available, other). A person who is already in theatre can be taken out of the plan this way too, which frees the theatre.
- **See the day list**, on the new Theatre page: each theatre in use, and its cases for the chosen day in time order, with the surgeon, the status and a "Late" mark
  on a booked case whose planned start was more than 15 minutes ago.
- **See the theatre report** for a range of up to one year (both dates included, by the day the case was planned).

## Rules the code keeps

- A theatre, a surgeon, an anaesthetist and a person are each in at most one live case at a time. Two live cases may touch (one ends as the next starts) but
  not overlap. A clinician counts in either role. Cancelled and done cases do not block anyone. The reason is given in the order theatre, surgeon,
  anaesthetist, person.
- The surgeon and the anaesthetist must be two different active clinicians of this clinic. The person must not be anonymised.
- A case cannot be planned for a time that has already gone.
- A step can only be done when the step before it is done, so the operation cannot start before both safety checks. A time cannot be before the one before it,
  nor in the future, and the first one cannot be before the person arrived.
- To bring the person in they must be here as a day case, an inpatient or an emergency (a visit that is going on). The case is then linked to that visit. An
  outpatient visit does not qualify.
- One theatre holds one person at a time, and a person is in one theatre at a time. The database refuses both even if the code were bypassed (partial unique
  indexes on cases that are in theatre, operating or finished).
- A case cannot be cancelled once the operation has started.
- A visit cannot be finished while its person is in theatre (`visits.finish` refuses it). Finish or cancel the theatre case first.
- Two people records that both have someone in theatre now cannot be merged until those cases are done.
- Audit trail: `theatre.add`, `theatre.rename`, `theatre.use`, `theatre.unuse`, `theatre.book`, `theatre.reschedule`, `theatre.bring_in`, `theatre.sign_in`,
  `theatre.time_out`, `theatre.start`, `theatre.end`, `theatre.sign_out`, `theatre.patient_out`, `theatre.cancel`. They say what happened (a priority or
  reason code), never the words or times typed.
- Front desk staff cannot open any theatre page or use any action. Another clinic's theatres, cases and people are never found.

## The report

Cases booked, done, cancelled (with the share and the reasons), still open, cases by urgency, late starts (the operation began more than 15 minutes after
its planned time), the share started on time, overruns (took longer than planned), operating minutes, the planned minutes of the same cases, the average
operation, and the cases and operating minutes by theatre.

## Privacy and records

- `theatre_cases` is part of the full copy of a person's record (`privacy.DIRECT`). `theatres` is a clinic list with nothing about any patient (`privacy.NOT_RECORDS`).
- A person with a case that is not done or cancelled cannot be anonymised yet. Anonymising keeps the cases, as for other clinical history.
- Merging two people moves the cases with them.

## Not in this version

- No theatre charges or tariffs, so nothing about a case reaches an invoice or a claim yet.
- No emergency pre-emption: a clash is always refused, even for an emergency case.
- No consumables, implants or instrument counts, no anaesthetic record, no WHO checklist item by item (each check is one recorded time), no recovery stage.
- No theatre sessions or templates, no waiting list for surgery, no staff roster beyond the surgeon and the anaesthetist, no scrub nurse or other team members.
- No opening hours for a theatre, no turnaround time between cases, no setting for how late counts as late (15 minutes for everyone).
- The report is not split by surgeon, specialty or day of the week, and has no chart.
- Tests: `tests/test_v87.py`.
