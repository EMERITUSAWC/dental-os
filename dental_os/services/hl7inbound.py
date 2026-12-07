"""Version 0.76: taking a patient in from another system's HL7 v2 message (ADT). One function, no web framework, so it is tested on its own.

What a message may do: add a patient or update one it added before. The other system's patient number is kept in migration_links
(kind 'hl7:patient', one per sending system), so the same message sent twice never makes two patients. What it may never do: archive
or delete a patient, change who the family head is, or switch on consent to messages or offers (a message from another system is not
the patient's agreement). A blank field in an update leaves what the clinic already has. Phone numbers are needed, as everywhere in
Dental OS; a message without a usable one is answered with an error that says so, and the sender can fix it.

Every reply is an HL7 ACK. AA means taken. AE means this message has a problem the sender can fix (the text says which). AR means this
kind of message is not accepted here. A possible duplicate is never merged by guesswork: it is refused with AE, and the sender is told
to ask the clinic to link the two records."""
from . import audit, hl7v2 as H, patients as P

KIND = "hl7:patient"
MERGE_FIELDS = ("first_name", "last_name", "dob", "gender", "phone", "email", "address")


def _sender(msg):
    return f"{msg.msh.get(3)}|{msg.msh.get(4)}"


def receive(db, clinic, key, raw, now=None):
    """Handle one inbound message for this clinic. Returns the ACK text to send back. The caller commits when it is not an error."""
    try:
        msg = H.parse(raw)
    except H.Hl7Error as exc:
        return H.nack(exc.text, exc.code, now=now), False
    try:
        info = H.patient_from_adt(msg)
        if not info["mrn"]:
            raise H.Hl7Error("The patient's id (PID-3) is needed so the same patient is found next time.")
        source = f"{_sender(msg)}|{info['mrn']}"
        if len(source) > 300:
            raise H.Hl7Error("The sender and patient id are too long.")
    except H.Hl7Error as exc:
        return H.ack(msg, exc.code, exc.text, now=now), False

    link = db.execute("SELECT * FROM migration_links WHERE clinic_id = ? AND kind = ? AND source_id = ?", (clinic["id"], KIND, source)).fetchone()
    row = P.get(db, clinic["id"], link["new_id"]) if link else None
    incoming = {"first_name": info["given"], "last_name": info["family"], "dob": info["dob"] or "", "gender": info["gender"],
                "phone": info["phone"], "email": info["email"], "address": info["address"]}
    try:
        if row:
            form = {k: ("" if row[k] is None else str(row[k])) for k in P.FIELDS if k != "guarantor_id"}
            form["guarantor_id"] = "" if row["guarantor_id"] is None else str(row["guarantor_id"])
            form["reminders_ok"] = "1" if row["reminders_ok"] else ""
            form["offers_ok"] = "1" if row["offers_ok"] else ""
            for k in MERGE_FIELDS:
                if incoming[k]:
                    form[k] = incoming[k]
            data = P.clean(form, db, clinic["id"], patient_id=row["id"], country=clinic["country"])
            P.update(db, clinic["id"], None, row["id"], data)
            pid, what = row["id"], "updated"
        else:
            data = P.clean(dict(incoming, preferred_contact="whatsapp"), db, clinic["id"], country=clinic["country"])
            pid = P.create(db, clinic["id"], None, data)
            if link:
                db.execute("UPDATE migration_links SET new_id = ? WHERE id = ?", (pid, link["id"]))
            else:
                db.execute("INSERT INTO migration_links(clinic_id, kind, source_id, new_id) VALUES (?,?,?,?)", (clinic["id"], KIND, source, pid))
            what = "created"
    except P.ValidationError as exc:
        db.rollback()
        return H.ack(msg, "AE", "; ".join(f"{k}: {v}" for k, v in exc.errors.items()), now=now), False
    except P.DuplicateWarning:
        db.rollback()
        return H.ack(msg, "AE", "A patient like this may already be at the clinic. It was not added. Ask the clinic to link the two records.", now=now), False
    audit.log(db, clinic["id"], None, "hl7.patient", "patient", pid, f"{key['name'][:40]}: {msg.event} {what}")
    return H.ack(msg, "AA", f"Patient {what}.", now=now), True
