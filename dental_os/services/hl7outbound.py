"""Version 0.77: sending HL7 v2. A webhook address can be set to take HL7 instead of JSON. The queue, the retries, the signing and the
protection against private addresses are the webhook ones; this file only does two jobs:

  render(): turn a queued webhook message into the HL7 message for it, just before it is sent.
  read_ack(): read the receiver's reply, so a reply that says "rejected" is never counted as delivered.

Only what the webhook messages already carry goes out: the patient's name, date of birth, sex, phone, email and address, and for an
appointment its time, length, kind and dentist, and for a visit (0.221) its kind, ward, bed and times. Never clinical notes, the reason
for a visit or why one was broken, or message text."""
import json
import re

from . import hl7v2 as H

HL7_EVENTS = {
    "patient.created": "A patient was added (ADT A04)",
    "patient.updated": "A patient's details changed (ADT A08)",
    "appointment.booked": "An appointment was booked or moved (SIU S12)",
    "appointment.updated": "An appointment was changed, completed, missed or cancelled (SIU S14, S15 or S26)",
    "visit.started": "A visit began (ADT A01 for an inpatient or day case, A04 for an emergency or outpatient)",
    "visit.moved": "A person was given a bed or moved to another (ADT A02)",
    "visit.finished": "A visit ended (ADT A03)",
    "visit.move_cancelled": "A bed given or a move was taken back (ADT A12). Also sent to an address that asked for moves.",
}
MIME = "application/hl7-v2"
SENDER_NOTE_LIMIT = 200


class Unsendable(Exception):
    """This message cannot be turned into HL7, now or on a retry. The reason is shown to staff."""


def control_id(delivery_id):
    return f"DOS{int(delivery_id)}"


def _payload(delivery):
    try:
        doc = json.loads(delivery["payload"])
    except (TypeError, ValueError):
        doc = None
    data = doc.get("data") if isinstance(doc, dict) else None
    if not isinstance(data, dict) or not data:
        raise Unsendable("The content was removed, so there is nothing to send.")
    return data


def _patient(db, clinic_id, patient_id):
    row = db.execute("SELECT * FROM patients WHERE id = ? AND clinic_id = ?", (patient_id, clinic_id)).fetchone()
    if not row:
        raise Unsendable("The patient is no longer on file.")
    return row


def render(db, delivery, clinic, now=None):
    """The HL7 text for one queued webhook message. Raises Unsendable when there is no HL7 form for it."""
    event, cid = delivery["event"], control_id(delivery["id"])
    if event == "ping":
        # HL7 has no "ping". A test message is a patient flagged as a test (MSH-11 = T), which receivers are told not to file.
        test = {"id": 0, "first_name": "DENTALOS", "last_name": "TEST", "dob": "2000-01-01", "gender": None, "phone": None,
                "email": None, "address": None}
        return H.adt_a04(test, clinic, cid, now, processing="T")
    if event in ("patient.created", "patient.updated"):
        data = _payload(delivery)
        if not data.get("id") or not data.get("last_name"):
            raise Unsendable("The patient details are incomplete.")
        return H.adt_a04(data, clinic, cid, now, event="A04" if event == "patient.created" else "A08")
    if event in ("appointment.booked", "appointment.updated"):
        data = _payload(delivery)
        if not data.get("start_at"):
            raise Unsendable("The appointment has no time yet, so there is nothing to send.")
        patient = _patient(db, delivery["clinic_id"], data.get("patient_id"))
        provider = db.execute("SELECT name FROM providers WHERE id = ? AND clinic_id = ?", (data.get("provider_id"), delivery["clinic_id"])).fetchone() \
            if data.get("provider_id") else None
        if event == "appointment.booked":
            sched = "S12"
        else:
            sched = H.siu_status(data.get("status"), data.get("break_reason"))[1] or "S14"
        return H.siu_s12(data, patient, clinic, provider["name"] if provider else "", cid, now, event=sched)
    if event in ("visit.started", "visit.moved", "visit.finished", "visit.move_cancelled"):
        data = _payload(delivery)
        if not data.get("id"):
            raise Unsendable("The visit details are incomplete.")
        patient = _patient(db, delivery["clinic_id"], data.get("patient_id"))
        if event == "visit.started":
            adt = "A01" if H.PATIENT_CLASS.get(data.get("visit_type")) == "I" else "A04"
        else:
            adt = {"visit.moved": "A02", "visit.move_cancelled": "A12"}.get(event, "A03")
        doctor = db.execute("SELECT name FROM providers WHERE id = ? AND clinic_id = ?", (data.get("provider_id"), delivery["clinic_id"])).fetchone() \
            if data.get("provider_id") else None                                                          # 0.238: the name from this clinic's own list
        return H.adt_visit(patient, clinic, cid, adt, dict(data, provider=doctor["name"] if doctor else ""), now)
    raise Unsendable("This kind of event has no HL7 form. Only patient, appointment and visit events can be sent as HL7.")


def read_ack(body):
    """What the receiver said. Returns (verdict, text):
       'ok'     the reply is an HL7 acknowledgement that accepts the message (AA or CA)
       'retry'  it reports an error that may pass (AE or CE): try again on the usual schedule
       'reject' it refuses the message (AR or CR): trying again with the same message cannot help
       'none'   there is no HL7 reply (an empty body, or something else). The HTTP status alone decides, as for any webhook."""
    if not body:
        return "none", ""
    try:
        msg = H.parse(body)
        msa = msg.first("MSA")
        if msa is None:
            return "none", ""
        code = (msa.get(1) or "").strip().upper()
        text = (msa.get(3) or "").strip()
        err = msg.first("ERR")
        if err is not None:
            text = (err.get(7) or text).strip()
    except H.Hl7Error:
        # Something we will not parse in full (a newer HL7 version, say). A refusal in it must still not count as delivered.
        raw = body.decode("utf-8", "replace") if isinstance(body, (bytes, bytearray)) else str(body)
        hit = re.search(r"(?:^|[\r\n\x0b])MSA\|([A-Za-z]{2})\|[^|\r\n]*\|?([^|\r\n]*)", raw)
        if not hit:
            return "none", ""
        code, text = hit.group(1).upper(), hit.group(2).strip()
    text = " ".join(text.split())[:SENDER_NOTE_LIMIT]
    if code in ("AA", "CA"):
        return "ok", text
    if code in ("AR", "CR"):
        return "reject", text or "The receiver refused the message."
    if code in ("AE", "CE"):
        return "retry", text or "The receiver reported an error."
    return "none", ""
