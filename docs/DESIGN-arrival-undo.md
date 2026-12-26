# Design: taking back an arrival (HL7 A11) and a discharge (HL7 A13)

Written 26 December 2026, on main at 0.239. Nothing here is built. It is for Tell to approve before any code is written.

## Why this is a design and not a build

0.239 could send A12 because a bed step is small: one stay row, maybe one cleaning row. An arrival and a discharge are not small. This was read from the code, not guessed:

- `visits.arrive` either inserts a walk-in visit as "in", or turns a planned visit into "in" and overwrites its provider, place and reason with whatever was typed. The old values are not kept anywhere, so they cannot be put back exactly.
- `visits.finish` ends the visit, lets go of the bed, ends nursing care items, closes a waiting ward transfer and ends medicine rounds. None of those keep what they looked like before.
- 33 tables point at a visit (`REFERENCES visits(id)`): bed stays, ED episodes, triage changes, theatre cases, nursing observations, notes, care items and fluids, charges, referrals, ward medicine orders and doses, sepsis, VTE, pressure, handover, falls, nutrition, delirium, discharge plans, child observations, infection alerts, invasive devices, medicine reconciliation, ward transfers and more. Taking an arrival back while any of them holds a row would leave clinical records on a visit that never happened.

So the honest rule is: **an arrival or a discharge can be taken back only while nothing else has been recorded on the visit.** That is a real, checkable rule, and it covers the common mistake (the wrong person clicked "arrived", or "finished" pressed too soon).

## The rule that makes it safe

1. A generic check, written once: the visit has no row in any table that references it, other than the visit itself and (for a discharge) rows the discharge itself created. The list comes from the database's own foreign-key list, not a hand-kept list, so a table added later is covered automatically.
2. A test that fails if a table references a visit and is not covered by the check. This is the guard that stops the rule going quietly wrong in 0.250.
3. A time limit, 60 minutes, as for the bed step.
4. Only a clinical user, with an audit line (`visit.undo_arrive`, `visit.undo_finish`) that carries no typed words.
5. A refusal says why and stores nothing, as in 0.239.

## 0.240: take back an arrival, and send A11 (cancel admit)

- **Walk-in** (no earlier plan): the visit becomes "cancelled", with the fixed reason "Arrival taken back". It is not deleted, so the audit trail still points at something.
- **Planned visit that began**: goes back to "planned". To make that exact, a small table `visit_arrival_snapshots` keeps the provider, place and reason as they were just before arrival. It is clinic data, one row per arrival, and is added to `privacy.py`. Visits that began before this version have no snapshot and can only be refused, with a plain message.
- **Emergency visits** are always walk-ins (an emergency cannot be planned), so they become "cancelled". The triage level stays on the row; the database check allows that.
- **Refused if**: the person has a bed (take the bed step back first, which 0.239 allows), any dependent row exists, the visit is not "in", or 60 minutes have passed.
- **Telling other systems**: a new event `visit.start_cancelled`, sent as ADT A11 with PV1-44 as the arrival time that is being cancelled and PV1-3 empty. Same filter rule as A12: a receiver that asked for `visit.started` also gets it.
- Tests first, French, privacy entry, docs, SQLite and PostgreSQL, deliberate breaks, as every step.

## 0.241: reopen a discharge, and send A13 (cancel discharge)

- Allowed only for a visit that finished with no dependent rows other than its own bed stays, and within 60 minutes. That keeps the nursing, medicine-round and transfer side effects of `finish` irrelevant, because none of those rows can exist.
- The visit goes back to "in", with `ended_at` and the way of leaving cleared. The last bed stay is reopened only if its bed is still free, in use and uncharged, with the same rules as 0.239. If the bed is gone, the discharge is reopened without a bed and the screen says so.
- A day case or inpatient that finished as "admitted" from the emergency department is NOT reopened here: that step also started an inpatient stay, so it needs its own rule.
- Event `visit.finish_cancelled`, sent as ADT A13 with PV1-3 as the bed the person is back in, if any.

## A08 (corrected stay)

Not planned. A08 means "this visit's details were changed". Dental OS only changes the bed (A02), the doctor and the place on a visit through steps that already send what they should. If Tell wants it, it is a small step after 0.241: send A08 when staff correct the reason, place or doctor on a visit that is still open.

## What this does not fix

- A visit that has any clinical record cannot be taken back. That is on purpose. Undoing clinical records needs a clinician's decision about each kind of record, and is a much larger piece of work.
- Nothing here is clinician-reviewed.
- The new buttons would not have been seen in a real browser until Tell opens them.

## Recommendation

Build 0.240 first, then 0.241. Do the generic dependent-row check and its guard test first inside 0.240, because 0.241 depends on it.
