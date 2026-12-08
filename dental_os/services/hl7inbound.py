"""Versions 0.76 and 0.78: taking in another system's HL7 v2 messages. No web framework, so it is tested on its own.

What a message may do. ADT (0.76): add a patient or update one it added before. ORU^R01 (0.78): file lab or hospital results against a
patient. ORM^O01 (0.78): receive an order, give the front desk a job for it, and cancel or change it later. SIU S12, S14, S15, S26
(0.78): book, move, cancel or mark as missed an appointment in the diary.

The other system's numbers are kept so the same message sent twice never makes two of anything. A patient's number is kept in
migration_links (kind 'hl7:patient', one per sending system); an appointment's in the same table (kind 'hl7:appointment'); a result
and an order are found again by the sender and their own numbers.

What a message may never do: archive or delete a patient, change who the family head is, switch on consent to messages or offers
(another system is not the patient's agreement), overwrite a final result with a preliminary one, or file anything against a patient
whose name or birthday does not match the record the sent id points to. Results, orders and appointments never create a patient:
the patient must be sent first (ADT), so a typo in an id cannot make a stranger.

Every reply is an HL7 ACK. AA means taken. AE means this message has a problem the sender can fix (the text says which). AR means this
kind of message is not accepted here. A possible duplicate patient is never merged by guesswork: it is refused with AE, and the sender
is told to ask the clinic to link the two records."""
from datetime import datetime, timedelta, timezone

from . import audit, hl7v2 as H, patients as P, scheduling as S, tasks as T, throttle
from .timeutil import now_local, parse_dt

KIND = "hl7:patient"
APPT_KIND = "hl7:appointment"
MERGE_FIELDS = ("first_name", "last_name", "dob", "gender", "phone", "email", "address")
CRITICAL_FLAGS = ("HH", "LL", "AA")             # table 0078: critically high, critically low, abnormal alert. These make an urgent task.
RANK = {"preliminary": 0, "final": 1, "corrected": 2}
TAKES = "ADT (A01, A04, A08, A28, A31), ORU^R01, ORM^O01 and SIU (S12, S14, S15, S26)"


def _sender(msg):
    return f"{msg.msh.get(3)}|{msg.msh.get(4)}"


def gate(db, key, limit):
    """Whether this key may send a message now, for every door (the web address and the socket). None when it may; otherwise
    ("forbidden" | "throttled", the words to say). A permitted call is counted, and the caller commits at once, or a flood of
    refused messages is never slowed."""
    if key["access"] != "write" or key["fhir"]:
        return "forbidden", "This key cannot add or change patients. Make a read and write key under Tools, API and webhooks."
    if not throttle.allow(db, f"hl7:{key['id']}", limit, 1):
        return "throttled", f"Too many requests. The limit is {limit} a minute for each key."
    return None


def receive(db, clinic, key, raw, now=None):
    """Handle one inbound message for this clinic. Returns (ACK text, taken). The caller commits when it was taken."""
    try:
        msg = H.parse(raw)
    except H.Hl7Error as exc:
        return H.nack(exc.text, exc.code, now=now), False
    handler = HANDLERS.get(msg.type)
    if handler is None:
        return H.ack(msg, "AR", f"{msg.type}^{msg.event} is not a message this system takes. It takes {TAKES}.", now=now), False
    try:
        text = handler(db, clinic, key, msg)
    except H.Hl7Error as exc:
        db.rollback()
        return H.ack(msg, exc.code, exc.text, now=now), False
    return H.ack(msg, "AA", text, now=now), True


# ---------------------------------------------------------------------------------------------------------- finding the patient
def _same_words(a, b):
    return bool(H.name_tokens(a) & H.name_tokens(b))


def _find_patient(db, clinic, msg, ref):
    """The patient a result, order or appointment is about. The id is looked up first (the sending system's own, or ours echoed back),
    and then the name and birthday in the message must agree with the record, so a wrong id never files something against a stranger."""
    cid = clinic["id"]
    mrn = ref["mrn"]
    row = None
    if ref["authority"] == f"CLINIC{cid}" and mrn.isdigit():
        row = P.get(db, cid, int(mrn))
    else:
        link = db.execute("SELECT * FROM migration_links WHERE clinic_id = ? AND kind = ? AND source_id = ?",
                          (cid, KIND, f"{_sender(msg)}|{mrn}")).fetchone()
        if link:
            row = P.get(db, cid, link["new_id"])
        else:
            found = {r["new_id"] for r in db.execute("SELECT source_id, new_id FROM migration_links WHERE clinic_id = ? AND kind = ? AND source_id LIKE ?",
                                                     (cid, KIND, "%|" + mrn.replace("%", "").replace("_", "")[:100] + "%")).fetchall()
                     if r["source_id"].endswith("|" + mrn)}
            if len(found) > 1:
                raise H.Hl7Error(f"Nothing was stored, because more than one patient here has the id '{mrn}'. Send it from the system that registered the patient.")
            if found:
                row = P.get(db, cid, found.pop())
    if row is None:
        raise H.Hl7Error(f"The patient with id '{mrn}' is not known here. Send the patient first (ADT A04), then send this again.")
    if row["status"] != "active":
        raise H.Hl7Error(f"The record for patient id '{mrn}' is archived, so nothing can be added to it.")
    same_dob = not (ref["dob"] and row["dob"] and ref["dob"] != row["dob"])
    if not (_same_words(ref["family"], row["last_name"]) and (not ref["given"] or _same_words(ref["given"], row["first_name"])) and same_dob):
        raise H.Hl7Error(f"The name or birthday in the message does not match the patient record that id '{mrn}' points to. Nothing was stored.")
    return row


def _who(row):
    return f"{row['first_name']} {row['last_name']}".strip()


# ---------------------------------------------------------------------------------------------------------- ADT: a patient
def _patient(db, clinic, key, msg):
    info = H.patient_from_adt(msg)
    if not info["mrn"]:
        raise H.Hl7Error("The patient's id (PID-3) is needed so the same patient is found next time.")
    source = f"{_sender(msg)}|{info['mrn']}"
    if len(source) > 300:
        raise H.Hl7Error("The sender and patient id are too long.")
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
        raise H.Hl7Error("; ".join(f"{k}: {v}" for k, v in exc.errors.items())) from None
    except P.DuplicateWarning:
        raise H.Hl7Error("A patient like this may already be at the clinic. It was not added. Ask the clinic to link the two records.") from None
    audit.log(db, clinic["id"], None, "hl7.patient", "patient", pid, f"{key['name'][:40]}: {msg.event} {what}")
    return f"Patient {what}."


# ---------------------------------------------------------------------------------------------------------- ORU: results
def _result_task(db, clinic, row, r):
    value = f"{r['value']} {r['units']}".strip()
    T.add(db, clinic, None, f"Critical result: {r['name']} {value} for {_who(row)}"[:150], priority="urgent", patient_id=row["id"],
          due_on=now_local(clinic["timezone"]).date().isoformat(),
          detail=f"{r['name']}: {value} (flag {r['flag']}, range {r['range'] or 'not given'}). Status {r['status_word']}. Check it and act on it today.")


def _result(db, clinic, row, source, r):
    """File one result. Returns what happened: new, updated, corrected, cancelled or unchanged."""
    cid = clinic["id"]
    old = db.execute("""SELECT * FROM external_results WHERE clinic_id = ? AND source = ? AND filler_number = ? AND placer_number = ?
                        AND panel_code = ? AND code = ? AND set_id = ?""",
                     (cid, source, r["filler"], r["placer"], r["panel_code"], r["code"], r["set_id"])).fetchone()
    critical = r["flag"] in CRITICAL_FLAGS and r["status_word"] != "cancelled"
    if old is None:
        db.execute("""INSERT INTO external_results(clinic_id, patient_id, source, placer_number, filler_number, panel_code, panel_name, set_id,
                      code, name, value, units, ref_range, flag, status, observed_at, note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (cid, row["id"], source, r["placer"], r["filler"], r["panel_code"], r["panel_name"], r["set_id"], r["code"], r["name"],
                    r["value"], r["units"], r["range"], r["flag"], r["status_word"], r["observed_at"], r["note"]))
        if critical:
            _result_task(db, clinic, row, r)
        return "new"
    if old["patient_id"] != row["id"]:
        raise H.Hl7Error(f"The result {r['code']} for order {r['filler'] or r['placer'] or '(no number)'} was already filed against a different patient. Nothing was stored.")
    if r["status_word"] == "cancelled":
        if old["status"] == "cancelled":
            return "unchanged"
        db.execute("UPDATE external_results SET status = 'cancelled', previous_value = ?, updated_at = datetime('now') WHERE id = ?", (old["value"], old["id"]))
        return "cancelled"
    if old["status"] != "cancelled" and RANK[r["status_word"]] < RANK[old["status"]]:
        return "unchanged"                                                       # a late preliminary never replaces a final result
    same = all((old[k] or "") == (r[v] or "") for k, v in (("value", "value"), ("units", "units"), ("ref_range", "range"), ("flag", "flag"), ("observed_at", "observed_at"), ("note", "note")))
    if same and old["status"] == r["status_word"]:
        return "unchanged"
    if old["status"] == "cancelled":
        how = "corrected"
    elif old["status"] in ("final", "corrected") and (r["value"] != old["value"] or r["status_word"] == "corrected"):
        how = "corrected"
    else:
        how = "updated"
    previous = old["value"] if old["status"] in ("final", "corrected", "cancelled") and old["value"] != r["value"] else old["previous_value"]
    db.execute("""UPDATE external_results SET value = ?, units = ?, ref_range = ?, flag = ?, status = ?, observed_at = ?, note = ?, panel_name = ?,
                  previous_value = ?, updated_at = datetime('now') WHERE id = ?""",
               (r["value"], r["units"], r["range"], r["flag"], r["status_word"], r["observed_at"], r["note"], r["panel_name"], previous, old["id"]))
    if critical and (r["value"] != old["value"] or old["flag"] not in CRITICAL_FLAGS):
        _result_task(db, clinic, row, r)
    return how


def _results(db, clinic, key, msg):
    info = H.result_from_oru(msg)
    row = _find_patient(db, clinic, msg, info["patient"])
    source = _sender(msg)
    counts = {"new": 0, "updated": 0, "corrected": 0, "cancelled": 0, "unchanged": 0}
    for r in info["results"]:
        counts[_result(db, clinic, row, source, r)] += 1
    parts = [f"{counts[k]} {k}" for k in ("new", "updated", "corrected", "cancelled", "unchanged") if counts[k]]
    if parts and counts["unchanged"] != len(info["results"]):
        audit.log(db, clinic["id"], None, "hl7.result", "patient", row["id"],
                  f"{key['name'][:40]}: " + ", ".join(f"{counts[k]} {k}" for k in ("new", "updated", "corrected", "cancelled") if counts[k]))
    return "Results: " + ", ".join(parts) + "."


# ---------------------------------------------------------------------------------------------------------- ORM: orders
def _order_task_text(row, o, source):
    title = f"Order from {source.split('|')[-1] or source}: {o['service_name'] or o['service_code']} for {_who(row)}"[:150]
    bits = [f"Ordered by {o['ordered_by']}." if o["ordered_by"] else "", f"Why: {o['reason']}." if o["reason"] else "",
            o["note"], f"Their order number: {o['placer']}. Sent by {source.replace('|', ' at ')}."]
    return title, " ".join(b for b in bits if b)[:1000]


def _order(db, clinic, key, msg):
    info = H.order_from_orm(msg)
    row = _find_patient(db, clinic, msg, info["patient"])
    cid, source = clinic["id"], _sender(msg)
    o = info
    old = db.execute("SELECT * FROM external_orders WHERE clinic_id = ? AND source = ? AND placer_number = ?", (cid, source, o["placer"])).fetchone()
    if old and old["patient_id"] != row["id"]:
        raise H.Hl7Error(f"Order {o['placer']} was already filed against a different patient. Nothing was stored.")
    audit_note = f"{key['name'][:40]}: {o['control']} {o['placer']}"
    if o["control"] in ("CA", "DC"):
        if old is None:
            raise H.Hl7Error(f"Order {o['placer']} from {source.replace('|', ' at ')} was not found, so it could not be cancelled.")
        if old["status"] == "cancelled":
            return "Order already cancelled."
        db.execute("UPDATE external_orders SET status = 'cancelled', updated_at = datetime('now') WHERE id = ?", (old["id"],))
        if old["task_id"]:
            t = db.execute("SELECT status FROM tasks WHERE id = ? AND clinic_id = ?", (old["task_id"], cid)).fetchone()
            if t and t["status"] == "open":
                T.finish(db, clinic, None, old["task_id"], "cancelled", "The sender cancelled this order.")
        audit.log(db, cid, None, "hl7.order", "patient", row["id"], audit_note)
        return "Order cancelled."
    title, detail = _order_task_text(row, o, source)
    if old is None:
        due = (o["requested_for"] or "")[:10] or None
        tid = T.add(db, clinic, None, title, priority=o["priority"], patient_id=row["id"], due_on=due, detail=detail)
        db.execute("""INSERT INTO external_orders(clinic_id, patient_id, source, placer_number, filler_number, service_code, service_name, priority,
                      ordered_by, reason, note, ordered_at, requested_for, task_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (cid, row["id"], source, o["placer"], o["filler"], o["service_code"], o["service_name"], o["priority"], o["ordered_by"],
                    o["reason"], o["note"], o["ordered_at"], o["requested_for"], tid))
        audit.log(db, cid, None, "hl7.order", "patient", row["id"], audit_note)
        return "Order received."
    if o["control"] == "NW":
        return "Order already received."
    if old["status"] == "cancelled":
        raise H.Hl7Error(f"Order {o['placer']} was cancelled, so it cannot be changed. Send a new order instead.")
    fields = {"service_code": o["service_code"], "service_name": o["service_name"], "priority": o["priority"], "ordered_by": o["ordered_by"],
              "reason": o["reason"], "note": o["note"], "requested_for": o["requested_for"]}
    if all((old[k] or "") == (v or "") for k, v in fields.items()):
        return "Order unchanged."
    db.execute("""UPDATE external_orders SET service_code = ?, service_name = ?, priority = ?, ordered_by = ?, reason = ?, note = ?, requested_for = ?,
                  updated_at = datetime('now') WHERE id = ?""", (*fields.values(), old["id"]))
    if old["task_id"]:
        due = (o["requested_for"] or "")[:10] or None
        db.execute("UPDATE tasks SET title = ?, detail = ?, priority = ?, due_on = ? WHERE id = ? AND clinic_id = ? AND status = 'open'",
                   (title, detail, o["priority"], due, old["task_id"], cid))
    audit.log(db, cid, None, "hl7.order", "patient", row["id"], audit_note)
    return "Order changed."


# ---------------------------------------------------------------------------------------------------------- SIU: appointments
def _clinic_time(clinic, a):
    """The start as the clinic's own wall clock. A time that came with a zone is converted; one without is already the clinic's."""
    start = parse_dt(a["start"])
    if a["utc_offset"] is None:
        return start
    try:
        from zoneinfo import ZoneInfo
        zone = ZoneInfo(clinic["timezone"])
    except Exception:
        zone = timezone.utc
    return (start - timedelta(minutes=a["utc_offset"])).replace(tzinfo=timezone.utc).astimezone(zone).replace(tzinfo=None)


def _names(rows, cap=8):
    names = [r["name"] for r in rows]
    return ", ".join(names[:cap]) + (" and more" if len(names) > cap else "")


def _appointment(db, clinic, key, msg):
    a = H.appointment_from_siu(msg)
    row = _find_patient(db, clinic, msg, a["patient"])
    cid = clinic["id"]
    link_src = f"{_sender(msg)}|{a['appt_id']}"
    link = db.execute("SELECT * FROM migration_links WHERE clinic_id = ? AND kind = ? AND source_id = ?", (cid, APPT_KIND, link_src)).fetchone()
    appt = S.get_appointment(db, cid, link["new_id"]) if link else None
    if appt and appt["patient_id"] != row["id"]:
        raise H.Hl7Error(f"Appointment {a['appt_id']} belongs to a different patient here. Nothing was changed.")
    note = f"{key['name'][:40]}: {a['event']}"
    try:
        if a["event"] in ("S15", "S26"):
            if appt is None:
                raise H.Hl7Error(f"Appointment {a['appt_id']} was not found here, so it could not be changed.")
            if appt["status"] == "broken":
                return "Appointment already closed."
            reason = "cancelled" if a["event"] == "S15" else "missed"
            S.set_status(db, cid, None, appt["id"], "broken", reason)
            audit.log(db, cid, None, "hl7.appointment", "appointment", appt["id"], f"{note} {reason}")
            return "Appointment cancelled." if reason == "cancelled" else "Appointment marked as missed."
        providers = db.execute("SELECT * FROM providers WHERE clinic_id = ? AND active = 1 ORDER BY id", (cid,)).fetchall()
        prov = next((p for p in providers if H.name_tokens(p["name"]) == H.name_tokens(a["provider"])), None)
        if prov is None:
            raise H.Hl7Error(f"The dentist '{a['provider']}' is not one of this clinic's dentists. They are: {_names(providers)}.")
        if a["duration"] not in S.DURATIONS:
            raise H.Hl7Error(f"This clinic does not book {a['duration']} minutes. Lengths are {', '.join(str(d) for d in S.DURATIONS)}.")
        start = _clinic_time(clinic, a)
        chairs = db.execute("SELECT * FROM chairs WHERE clinic_id = ? AND active = 1 ORDER BY id", (cid,)).fetchall()
        chair_id = None
        if a["chair"]:
            chair = next((c for c in chairs if c["name"].casefold() == a["chair"].casefold()), None)
            if chair is None:
                raise H.Hl7Error(f"The chair '{a['chair']}' is not one of this clinic's chairs. They are: {_names(chairs)}.")
            chair_id = chair["id"]
        category = next((c for c in S.CATEGORIES if c.casefold() == a["category"].casefold()), None)
        notes = " ".join(x for x in ((f"Reason sent: {a['category']}." if a["category"] and not category else ""), a["note"]) if x) or None
        category = category or "Not sure yet"
        if appt is not None:
            same = (appt["status"] == "scheduled" and appt["start_at"] == start.strftime("%Y-%m-%d %H:%M") and appt["duration_min"] == a["duration"]
                    and appt["provider_id"] == prov["id"] and (chair_id is None or appt["chair_id"] == chair_id))
            if same:
                return "Appointment unchanged."
            if chair_id is None:
                chair_id = appt["chair_id"] if appt["chair_id"] and appt["status"] == "scheduled" else S._free_chair_at(db, clinic, prov["id"], row["id"], start, a["duration"])
            if chair_id is None:
                raise H.Hl7Error("No chair is free at that time.")
            S.place(db, clinic, None, appt["id"], prov["id"], chair_id, start, a["duration"])
            audit.log(db, cid, None, "hl7.appointment", "appointment", appt["id"], f"{note} moved")
            return "Appointment moved."
        if chair_id is None:
            chair_id = S._free_chair_at(db, clinic, prov["id"], row["id"], start, a["duration"])
            if chair_id is None:
                raise H.Hl7Error("No chair is free at that time, or the time is outside opening hours or already passed.")
        new_id = S.book(db, clinic, None, row["id"], prov["id"], chair_id, start, a["duration"], category=category, notes=notes)
        db.execute("INSERT INTO migration_links(clinic_id, kind, source_id, new_id) VALUES (?,?,?,?)", (cid, APPT_KIND, link_src, new_id))
        audit.log(db, cid, None, "hl7.appointment", "appointment", new_id, f"{note} booked")
        return "Appointment booked."
    except S.SchedulingError as exc:
        raise H.Hl7Error(str(exc)) from None


# ---------------------------------------------------------------------------------------------------------- reading it back
def results_for_patient(db, cid, pid):
    """Results sent in for a patient, newest first, grouped by the order they belong to: a list of {title, source, rows}."""
    rows = db.execute("""SELECT * FROM external_results WHERE clinic_id = ? AND patient_id = ?
                         ORDER BY COALESCE(observed_at, received_at) DESC, id""", (cid, pid)).fetchall()
    groups, index = [], {}
    for r in rows:
        k = (r["source"], r["filler_number"] or r["placer_number"], r["panel_code"])
        if k not in index:
            index[k] = {"title": r["panel_name"] or r["panel_code"] or "Results", "source": r["source"].replace("|", " at "),
                        "number": r["filler_number"] or r["placer_number"], "rows": []}
            groups.append(index[k])
        index[k]["rows"].append(r)
    return groups


def orders_for_patient(db, cid, pid):
    return db.execute("SELECT * FROM external_orders WHERE clinic_id = ? AND patient_id = ? ORDER BY id DESC", (cid, pid)).fetchall()


HANDLERS = {"ADT": _patient, "ORU": _results, "ORM": _order, "SIU": _appointment}
