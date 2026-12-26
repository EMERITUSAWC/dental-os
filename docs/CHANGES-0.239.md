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
- One existing test changed: `tests.test_v77` counts the events an HL7 address takes by default (7 to 8).

## Not in this version

- **A11 (cancel admit), A13 (cancel discharge) and A08 (corrected stay) are not built, on purpose.** Dental OS has no way to undo an arrival or
  reopen a discharge (see 0.221: "Dental OS does not undo these steps"), so there is nothing true to send. Building them means undoing an
  arrival and a discharge, which touch about twenty clinical tables (charges, nursing, medicine rounds, transfers and more). Each needs its own
  careful step, and a clinician's view on what may be undone.
- Taking back a release.
- The ward board button was not looked at in a real browser.
- Nothing here is clinician-reviewed.

## What was checked

- Tests first: `tests.test_v239` was run before any code was written. 35 of its 37 tests failed (5 failures, 30 errors, the missing function, the missing event and the missing route and button). After the code, 5 of those tests were wrong in their own data (a patient field name, a status word, an audit column name, the seconds in an HL7 time) and were corrected, not the code. The module now has 41 tests: 4 were added after the first break-run showed refusals nothing pinned down.
- Whole suite on SQLite, on this tree: 226 modules, 4,183 tests, none failed.
- Whole suite on PostgreSQL 16, on this tree: 226 modules. All passed except `tests.test_v14` (28 tests, 1 failure), the failure `CLAUDE.md` says to expect on a server built without ICU. This server's ICU build was not checked, so that reason is not confirmed here. `tests.test_all` errored in that run because the PostgreSQL server took more than 60 seconds to start for the first module; it was run again alone afterwards: 43 tests, OK.
- Deliberate breaks: 48 changes were made on purpose to the A12 builder, the renderer, the event lists, the receiver filter, every refusal in `wards.undo_last`, the stay and cleaning updates, the audit line, the message, the route guard and the button. 38 were caught by the tests as first written. 7 more were caught after tests were added for the gaps they showed (the visit-finished message, a released bed, someone else using the bed and leaving, the ward out of use, the bed out of use, and a bed flagged for cleaning for another reason). 3 were not caught and do not change behaviour: the clinic filter on the latest-stay query (visit numbers are unique across clinics and the visit is already checked against the clinic), one of two conditions that always agree (an open stay in that bed always started at or after the earlier stay ended), and an edit that changed nothing. Three of the first break-run results were wrong, because the change hit the identical line in `assign`; they were run again against the right line.
- Related modules run again on SQLite before the full run: `test_v09`, `test_v10`, `test_v66`, `test_v81`, `test_v221` to `test_v224`, `test_v238`, `test_v76`, `test_v67`, `test_v03`, `test_v04`. `tests.test_v77` first failed (the HL7 default events went from 7 to 8) and the test was changed to say 8.
- Not checked: messages read by any other HL7 engine, the ward board in a real browser, GitHub Actions (the account is locked for billing, so CI has never started a job), and nothing is clinician-reviewed.
