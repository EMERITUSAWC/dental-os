# Changes in 0.239: take back the last bed step, and tell other systems with HL7 A12

A bed given to the wrong person, or a move to the wrong bed, was fixed by hand: release and give again. That left a false stay in the record
and, for an HL7 address, a false A02. This step lets staff take back the last bed step for an hour, and tells a receiver with the HL7 message
made for it, A12 (cancel transfer).

## What a clinic gets

- **A button on the ward board**: "Undo the last bed step", next to Release, for each person in a bed.
- **What it takes back.** The latest bed step of a person who is here, for 60 minutes: a bed just given (the person has no bed again) or a move
  (the person goes back to the bed before, with the stay in it reopened as if they had never left). Only the latest step, and one at a time.
  A release is not taken back here.
- **What stops it.** The person has finished their visit; there is no bed step; more than an hour has passed; the bed before has been given to
  someone else, is out of use, or is waiting to be cleaned; or the stay in the bed before has been charged (even if the charge was voided).
  Each refusal says why and changes nothing.
- **Cleaning.** A cleaning that the move started for the bed before is removed with it. A bed that was already cleaned keeps its record. The bed
  that was given by mistake is not sent for cleaning.
- **Who may.** Anyone who may already give, move or release a bed (a clinical user). Front desk gets a refusal.
- **Audit.** `bed.undo` on the visit, with the word `move` or `assign`. Never anything typed.

## Telling other systems

- A new event, `visit.move_cancelled`. An HL7 address gets ADT A12 with PV1-3 set to the bed the person went back to, as the standard asks. If
  there is no bed to go back to, PV1-3 is empty. PV1-6 (the earlier place) and the discharge fields are left empty. EVN-6 is the time it was
  taken back. The visit number is in PV1-19, as in the other visit messages.
- An address that asked only for `visit.moved` also gets A12. Without it, a receiver that follows beds would keep the wrong one.
- A JSON address gets the same event with the visit number, ward name, bed label and time, and no typed words.
- The new event is in the lists a clinic ticks on the set-up page. An HL7 address with nothing ticked gets it with the others.
- A refused undo sends nothing. Another clinic's visit is never sent.

## What goes out, and what never does

- Out, new: that a bed step was taken back, and the bed the person is back in.
- Never out, still: the reason for the visit, the place typed on it, its note, the triage level or any clinical words.

## Rules the code keeps

- `wards.undo_last(db, clinic, user_id, visit_id, now=None)` holds the rules. The view is thin: `POST /wards/undo`, a clinical user only.
- The wrong stay is deleted and the earlier one reopened in one go with the audit line and the message, so a failure part way leaves nothing
  half done.
- `hl7v2.adt_visit` accepts A12. `webhooks._wants` sends `visit.move_cancelled` to an address that asked for `visit.moved`.
- French: one button label and eight messages in `i18n_fr_staff186.py`. Patient-facing words did not change.
- Two existing tests changed: `tests.test_v77` counts the events an HL7 address takes by default (7 to 8).

## Not in this version

- **A11 (cancel admit), A13 (cancel discharge) and A08 (corrected stay) are not built, on purpose.** Dental OS has no way to undo an arrival or
  reopen a discharge (see 0.221: "Dental OS does not undo these steps"), so there is nothing true to send. Building them means undoing an
  arrival and a discharge, which touch about twenty clinical tables (charges, nursing, medicine rounds, transfers and more). Each needs its own
  careful step, and a clinician's view on what may be undone.
- Taking back a release.
- The ward board button was not looked at in a real browser.
- Nothing here is clinician-reviewed.

## What was checked

(Filled in below, once the runs are done.)
