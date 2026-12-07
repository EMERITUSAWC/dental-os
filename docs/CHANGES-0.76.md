# Changes in 0.76: HL7 v2, the first step toward HealthOS

- `services/hl7v2.py`: `parse` (v2.3 to v2.8, declared separators, escapes, size and segment limits), `escape`, `segment` and
  `segment_at`, `ack` and `nack` (full reason in ERR-7, MSA-3 cut to 80 characters), `patient_from_adt`, and the builders `adt_a04`,
  `siu_s12` and `oru_r01`. No database, no network.
- `services/hl7inbound.py`: `receive` turns an ADT message into a created or updated patient. The sender's patient number is kept
  in `migration_links` (kind `hl7:patient`, one per sending system), so no schema change. Consent flags, the family head and the
  archive state are never changed by a message; blank fields keep the clinic's data; a possible duplicate is refused.
- `hl7api.py`: `POST /api/hl7/v2`, read and write key only, 300 a minute per key (refused messages count), the reply is the ACK.
- Tools, API and webhooks page: a paragraph about the HL7 address.
- Not in this version: ORU, SIU and ORM coming in; MLLP over a socket; a screen listing received messages; hospital departments.
- Tests: `tests/test_v76.py` (45: 31 for the format, 14 for the door). Each was checked by breaking the code on purpose.
