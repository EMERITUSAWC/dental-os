# Changes in 0.78: taking HL7 v2 results, orders and appointments in

`POST /api/hl7/v2` (a read and write key, as in 0.76) now takes four kinds of message. The reply is always an HL7 ACK.

- **Results (ORU^R01).** Each OBX is filed in the new table `external_results`, kept as the sender wrote it and apart from the clinic's
  own records. A result is found again by the sender and its own numbers (order, panel, test code, set id), so a resend changes
  nothing and a correction changes the same row. Rules: a preliminary result never replaces a final one; a corrected result replaces
  the final one and keeps the old value (`previous_value`); a withdrawn result (status X) stays on record, struck through, with the
  value that was withdrawn. The reply says what happened: `Results: 2 new.`, `1 corrected`, `2 unchanged`.
- **Critical results.** A flag of HH, LL or AA on a new or changed result gives the front desk one urgent job on the task list, with
  the value. Sending the same message again does not make a second job. Other flags (L, H, A) are shown on the page only.
- **Orders (ORM^O01).** NW files the order in `external_orders` and gives the front desk a job (priority from ORC-7: S is urgent, A and
  T are high, R and the rest are normal; due on the date asked for, if any). CA or DC cancels the order and closes its job, unless
  someone already finished the job. XO changes the order and its job. The same new order sent twice is one order and one job.
- **Appointments (SIU S12, S14, S15, S26).** S12 books into the diary using the normal booking rules (opening hours, dentist and chair
  clashes, diary rules, not in the past). S14 moves it. S15 cancels it and S26 marks it missed. The sender's appointment id is kept in
  `migration_links` (kind `hl7:appointment`), so the same message twice is one appointment. The dentist is matched by name with titles
  ignored ("Dr Kofi Boateng" and "Boateng^Kofi"); the chair is matched by name, and if none is named the first free chair is used. A reason
  Dental OS does not list becomes "Not sure yet", with the sender's words in the notes. Lengths must be ones the diary offers. A time
  with a zone (for example `+0100`) is turned into the clinic's own time.
- **Finding the patient safely.** These messages never create a patient: send the patient first (ADT). The id is looked up first as
  the sending system's own id, then as the only patient any system registered under that id (more than one is an error, never a
  guess), then as our own number when the authority is `CLINIC<n>`. Whatever the id points to, the family name (and given name and
  birthday, when sent) must agree with the record, or the message is refused and nothing is stored. An archived or anonymised patient
  takes nothing.
- A message that is refused stores nothing: results, jobs, orders and bookings in one message all go in or none do.
- New tab **Results** on the patient (managers, dentists and assistants, as for vitals): results grouped by order, flags, a corrected
  value and what it replaced, and the orders sent in. Hostile text in a message is shown as plain text.
- The new tables are in the privacy copy of a person's record (`external_results`, `external_orders`); anonymising a person clears the
  free text (comments, reasons, who ordered). They move with a patient merge.
- Audit trail: `hl7.result`, `hl7.order` and `hl7.appointment`, with the key's name and what happened.
- Not in this version: sending results or orders out, MLLP over a socket, a screen for the raw received messages, DFT billing messages,
  results that need an attachment (ED and RP values are noted as "not stored"). An appointment that arrives by HL7 is announced to the
  clinic's own outgoing HL7 or JSON addresses like any other booking; if the sender is also set up to receive them, tick only the events
  it should get.
- Tests: `tests/test_v78.py` (76). One older test (`test_v76`) used ORU as its example of a refused message; it now uses MDM.
