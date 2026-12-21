# Changes in 0.220: HL7 messages out for a stay in hospital

Until now HL7 out told another system about patients (ADT A04 and A08) and appointments (SIU) only. A lab, a pharmacy or a hospital system
next to Dental OS heard nothing when a person was admitted, given a bed, moved or sent home. This version adds the three messages for that:
ADT A01 (admit), ADT A02 (transfer) and ADT A03 (discharge).

## What a clinic gets

- **Three new events on a webhook address:** `visit.admitted`, `visit.transferred` and `visit.discharged`. An address set to HL7 v2 gets them
  as ADT A01, A02 and A03. An address set to JSON gets them as JSON, with the same fields.
- **Admit (A01)** goes when an inpatient, day case or emergency visit begins, either as a walk-in or when a planned visit arrives. A planned
  visit sends nothing until the person is here.
- **Transfer (A02)** goes when a person is given a bed for the first time and each time they are moved to another bed or ward. It names the
  place they were in (PV1-6) and the place they are in now (PV1-3). The first bed has no place before.
- **Discharge (A03)** goes when a visit is finished, with the way they left and the time (PV1-36 and PV1-45). An emergency visit that is
  admitted sends an A03 for the emergency visit, then an A01 for the new inpatient stay, in that order.
- An **outpatient visit sends nothing**. Letting go of a bed alone (the person is still here) sends nothing.

## What goes out, and what never does

- Out: the person as in the registration message (PID), the kind of visit as the HL7 patient class (I for inpatient and day case, E for
  emergency), the ward name and bed label, the visit number, the doctor's name, the time they were admitted, the time of the move or
  discharge, and how they left as an HL7 table 0112 code (01 home, 02 transferred, 05 referred on, 07 left against advice, 09 admitted, 20 died).
- Never out: the reason for the visit, the visit note, the place staff typed, the triage level, or any clinical text. A test puts marker words in
  all of them and checks that none reaches the queue or the HL7 text.
- Left against the clock or without a code: leaving without being seen and leaving early have no honest HL7 code, so PV1-36 is left empty.

## Rules the code keeps

- The messages are queued in the same step as the change itself, so a change that fails or is refused queues nothing, and a change that is
  kept always has its message. Nothing waits for the network: the deliver command sends them, as for every webhook.
- An address made before this version keeps the four events it was set up with and does not start getting stay messages. An HL7 address made now
  with nothing ticked gets all seven. A JSON address that asked for everything (`*`) starts getting the three new events as JSON.
- A message for a person who is no longer on file, for a person or doctor of another clinic, or for a discharge with no time, cannot be turned
  into HL7 and is marked as such, as the appointment messages already are.
- The audit trail is unchanged: `visit.arrive`, `bed.assign`, `bed.move` and `visit.finish`. Sending a message adds no new audit line and
  never holds any words typed by anyone.
- No new table, no new setting, no new screen. The webhook set-up page lists the new events and says HL7 ticking none means all seven.
- No new French: the only words added to a page are event names and notes that were already plain text on that page.
- Service code: `hl7v2.adt_visit`, `services/stayhl7.py` (`place`, `emit`), `hl7outbound.render`. Hooks: `visits.arrive`, `visits.finish`,
  `visits.admit_from_emergency`, `wards.assign`, `wards.move`.

## Not in this version

- No A11 or A12 (cancel an admit or a transfer), A13 (cancel a discharge), or A08 for a stay that was corrected. A bed move that is corrected
  later by hand in the database is not announced.
- No receiver-specific profile. The PV1 fields used are the common ones (patient class, location, doctor, visit number, admit and discharge
  times and disposition). A receiver that needs others, or other codes for how a person left, needs a mapping for that site.
- Nothing is sent from a real hospital system yet. The messages have been parsed back by our own HL7 reader only, not by a third party's engine.
- The set-up page was not looked at in a real browser.

## What was checked

- The new module `tests.test_v220` (49 tests, written first and watched failing: 8 failures and 22 errors before any code) passes on SQLite and
  on PostgreSQL 16. `tests.test_v77` was changed in one place: an HL7 address that ticks nothing now gets seven events, not four.
- The whole suite on SQLite: 208 modules, 4,046 tests, all OK. On PostgreSQL: 208 modules, 4,046 tests, every module rc=0 except
  `tests.test_v14`, the known case-blind user name test that needs ICU in PostgreSQL.
- The new code was broken on purpose in 61 places (patient class, each discharge code, the place and time fields, the doctor, clinic filters,
  the emit calls, the order of the two messages for an emergency admit, the place read before a bed is let go). The first tests caught 48.
  Twelve of the 13 that got through were closed with new tests and then caught. The last one changes nothing a user can see: the discharge
  message holds the discharge time twice, as `at` and as `ended_at`, and the code can swap them because they are always equal.
- Not checked: the webhook set-up page in a real browser; the messages with any HL7 engine other than our own reader; GitHub Actions, which has
  never started a job because of the billing lock on the account.
