# Changes in 0.77: sending HL7 v2

- A webhook address now has a format: JSON (as before) or HL7 v2. New column `webhook_endpoints.format`, added to older databases
  on start-up, default `json`, so nothing already set up changes.
- HL7 addresses take patient events (`patient.created` as ADT A04, `patient.updated` as ADT A08) and appointment events
  (`appointment.booked` as SIU S12; `appointment.updated` as S14 changed, S15 cancelled or S26 did not come). Ticking none means all
  four. Payment, invoice, plan and online-booking events have no HL7 form and are never queued for an HL7 address.
- The queue, signing, retry schedule and the private-network checks are the webhook ones. The HL7 text is made when it is sent, so a
  retry carries the patient's details as they are then. The message number is `DOS` plus the delivery number, the same on every retry.
- `services/hl7outbound.py`: `render` (queued message to HL7) and `read_ack` (the receiver's reply). A reply of AA or CA is
  delivery; AE or CE is retried on the usual schedule; AR or CR is final (shown as "Gave up" with the receiver's reason, and "Try again"
  works after they fix their end). No HL7 in the reply: the web status alone decides, as for any webhook. A refusal in a version we
  cannot read in full still counts as a refusal.
- Only what the webhook messages already carry goes out. Appointment notes, the reason a visit was broken and any clinical detail never
  do. An appointment with no time yet (waiting list) is not sent as HL7. A patient anonymised after a message was queued is not sent.
- "Send a test" on an HL7 address sends a patient named TEST DENTALOS with MSH-11 = T (a test message, which receivers are told not to file).
- `hl7v2.py`: every message now declares UTF-8 in MSH-18, so accented names arrive intact; `adt_a04` takes `event` (A04 or A08) and
  `processing`; `siu_s12` takes `event` and puts the HL7 filler status (Booked, Complete, Cancelled, Noshow, Pending, Waitlist) in SCH-25
  in place of our own word. `https_post` can hand back the reply (`want_body`).
- Not in this version: ORU results going out (Dental OS holds no results to send), MLLP over a socket, billing messages (DFT), a
  screen for received messages. A booking that is moved goes out as S12 again with the same appointment number, because the webhook
  event does not say "moved".
- Tests: `tests/test_v77.py` (39). Thirteen deliberate breakages were each caught. One older test (`test_v76`) now expects "Booked" in SCH-25.
