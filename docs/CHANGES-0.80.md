# Changes in 0.80: visit types

Every visit is now one of four kinds, each with its own rules. This is the first step from a dental clinic towards a hospital: until now
Dental OS had diary bookings and treatment, but no idea of a person being in the building as an inpatient or an emergency.

## The four kinds

- **Outpatient:** seen and goes home. Ends as: went home, referred on, or left before it was finished.
- **Day case:** admitted for a procedure, home the same day. Ends as: went home, transferred, left against advice, or died. It cannot end on a
  later day: finish it and admit the person as an inpatient if they stay the night.
- **Inpatient:** admitted, and may stay for days. Same endings as a day case.
- **Emergency:** arrives unplanned. Every emergency visit has a **triage level from 1 to 5** (immediate, very urgent, urgent, standard,
  non-urgent: the names of the Manchester Triage System). Ends as: went home, referred, transferred, left against advice, left without being
  seen, or died.

A visit is **planned**, then the person is **here** (`in`), then it is **finished**. A planned visit can instead be **cancelled** (a reason is
needed) or marked **did not come**. An emergency cannot be planned: it is registered when the person arrives.

## Rules the code keeps

- A person has at most one visit open of each kind at a time (two inpatient stays at once is refused). A planned visit does not count.
- A triage level belongs to emergency visits only, and an emergency that is here or finished always has one (the database refuses it otherwise).
- A visit never ends before it began, and never in the future. A day case ends the day it began.
- **Admit** (emergency only) finishes the emergency visit as "admitted" and starts the inpatient stay at the same minute, linked back to it.
  If the person already has an open stay, nothing changes.
- A diary booking can be linked to one visit at a time (free again once that visit is cancelled or missed). It must be this patient's, in this clinic.
- An archived record takes no new visit. Another clinic's patients, dentists, diary bookings and visits are never found.
- Reason, place and note are limited to 200, 60 and 500 characters.
- Audit trail: `visit.plan`, `visit.arrive`, `visit.finish`, `visit.admit`, `visit.cancel`, `visit.no_show`. Each says the kind (and how it ended),
  never the words typed into the visit.

## Screens

- **Patient, new tab Visits** (managers, dentists and assistants, as for Vitals): register an arrival, plan a visit, and the history with the
  actions that fit each visit (they are here, did not come, cancel, finish, admit as an inpatient).
- **Visits** in the clinic menu: who is here now. The emergency list (most urgent first, then the longest wait, with minutes waiting), the
  inpatient stays (days so far), day cases and outpatients here now, and what is planned for today and later.
- Words typed into a visit are shown as plain text.

## Privacy and records

- Visits are in the full copy of a person's record and move with a patient merge.
- Anonymising a person clears the reason, place and note of their visits and keeps the kind, status, triage level and times.
- A person cannot be anonymised while a visit is planned or they are here now.

## Not in this version

- Wards and beds as a list with places that can be full: the place is typed text for now. That is the next step on the hospital list.
- Diagnosis and procedure codes on a visit, and hospital billing by visit: next after wards.
- Front desk staff cannot open these pages yet: registration clerks need their own limited view, which is not built.
- No webhook or HL7 message is sent when a visit starts or ends, and an incoming ADT A01, A03 or A04 does not make a visit yet.
- A merge of two records that each have an open stay of the same kind leaves two open stays, and the diary does not change by itself when
  a linked visit is finished.
- Tests: `tests/test_v80.py`.
