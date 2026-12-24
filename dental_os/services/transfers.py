"""Transfer requests between wards (version 0.223). A clinician asks for a person who is here to go to another ward, with a reason from a
fixed list. The receiving ward sees the request on the ward board and either takes the person, choosing a free bed on that ward (the move
is the ordinary bed move, so the bed charges, the activity log and the HL7 transfer message all follow), or declines with a reason from a
fixed list. The asker can cancel it. A person has one open request at a time, and an open request closes by itself when the visit ends.

Only fixed choices are kept, never words typed by anyone, so the activity log and the board show what happened without clinical text.
No web framework here."""
from . import audit, permissions, wards as W
from .timeutil import now_local, parse_dt, to_str

REASONS = {"step_up": "Needs a higher level of care", "step_down": "Ready for a lower level of care", "specialty": "Needs a specialty ward",
           "isolation": "Needs isolation", "capacity": "To free a bed on this ward", "other": "Another reason"}
DECLINE_REASONS = {"no_bed": "No bed free", "not_suitable": "Not suitable for this ward", "staffing": "Not enough staff",
                   "other": "Another reason"}


class TransferError(Exception):
    pass


def _now(clinic, now):
    return now or now_local(clinic["timezone"])


def _clinical(user):
    if not user or not permissions.can_clinical(user):
        raise TransferError("Only clinical staff can handle a transfer.")


def _whole(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def get(db, cid, tid):
    tid = _whole(tid)
    return db.execute("SELECT * FROM ward_transfers WHERE id = ? AND clinic_id = ?", (tid, cid)).fetchone() if tid else None


def open_for_visit(db, cid, visit_id):
    return db.execute("SELECT * FROM ward_transfers WHERE clinic_id = ? AND visit_id = ? AND status = 'requested'", (cid, visit_id)).fetchone()


def request(db, clinic, user, visit_id, to_ward_id, reason, now=None):
    """Ask for a person who is here, in a bed or waiting for one, to go to another ward. Returns the request's id."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    visit = db.execute("SELECT * FROM visits WHERE id = ? AND clinic_id = ?", (_whole(visit_id), cid)).fetchone() if _whole(visit_id) else None
    if not visit:
        raise TransferError("That visit was not found.")
    if visit["status"] != "in" or visit["visit_type"] not in W.BED_TYPES:
        raise TransferError("Only a person who is here in a bed, or waiting for one, can be transferred.")
    ward = W.get_ward(db, cid, _whole(to_ward_id)) if _whole(to_ward_id) else None
    if not ward or not ward["active"]:
        raise TransferError("Pick a ward that is in use.")
    if reason not in REASONS:
        raise TransferError("Pick a reason for the transfer from the list.")
    here = W.current(db, cid, visit["id"])
    from_ward = db.execute("SELECT ward_id FROM beds WHERE id = ?", (here["bed_id"],)).fetchone()["ward_id"] if here else None
    if from_ward == ward["id"]:
        raise TransferError("This person is on that ward already.")
    if open_for_visit(db, cid, visit["id"]):
        raise TransferError("This person already has a transfer waiting. Cancel it first to ask for another.")
    tid = db.execute("""INSERT INTO ward_transfers(clinic_id, visit_id, patient_id, from_ward_id, to_ward_id, reason, requested_by, requested_at)
                        VALUES (?,?,?,?,?,?,?,?)""", (cid, visit["id"], visit["patient_id"], from_ward, ward["id"], reason, user["id"], to_str(now))).lastrowid
    audit.log(db, cid, user["id"], "transfer.request", "visit", visit["id"], reason)
    return tid


def _open(db, cid, tid):
    row = get(db, cid, tid)
    if not row:
        raise TransferError("That transfer was not found.")
    if row["status"] != "requested":
        raise TransferError("That transfer is already closed.")
    return row


def _close(db, row, status, user_id, stamp, decline=None, bed_id=None):
    db.execute("""UPDATE ward_transfers SET status = ?, closed_by = ?, closed_at = ?, decline_reason = ?, bed_id = ?
                  WHERE id = ? AND status = 'requested'""",
               (status, user_id, max(stamp, row["requested_at"]), decline, bed_id, row["id"]))


def accept(db, clinic, user, tid, bed_id, now=None):
    """The receiving ward takes the person into one of its free beds."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    row = _open(db, cid, tid)
    bed = W.get_bed(db, cid, _whole(bed_id)) if _whole(bed_id) else None
    if not bed or bed["ward_id"] != row["to_ward_id"]:
        raise TransferError("Pick a free bed on the ward the person is going to.")
    try:
        if W.current(db, cid, row["visit_id"]):
            W.move(db, clinic, user["id"], row["visit_id"], bed["id"], now=now)
        else:
            W.assign(db, clinic, user["id"], row["visit_id"], bed["id"], now=now)
    except W.WardError as exc:
        raise TransferError(str(exc))
    _close(db, row, "done", user["id"], to_str(now), bed_id=bed["id"])
    audit.log(db, cid, user["id"], "transfer.accept", "visit", row["visit_id"], row["reason"])


def decline(db, clinic, user, tid, reason, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    row = _open(db, cid, tid)
    if reason not in DECLINE_REASONS:
        raise TransferError("Pick why the transfer is declined from the list.")
    _close(db, row, "declined", user["id"], to_str(now), decline=reason)
    audit.log(db, cid, user["id"], "transfer.decline", "visit", row["visit_id"], reason)


def cancel(db, clinic, user, tid, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    row = _open(db, cid, tid)
    _close(db, row, "cancelled", user["id"], to_str(now))
    audit.log(db, cid, user["id"], "transfer.cancel", "visit", row["visit_id"])


def end_visit(db, cid, visit_id, stamp):
    """The visit ended: a request still waiting closes as cancelled, by nobody, at that minute."""
    db.execute("""UPDATE ward_transfers SET status = 'cancelled', closed_at = CASE WHEN requested_at > ? THEN requested_at ELSE ? END
                  WHERE clinic_id = ? AND visit_id = ? AND status = 'requested'""", (stamp, stamp, cid, visit_id))


def waiting(db, clinic, now=None):
    """Every request still waiting, oldest first, with who, from where, to where and how long it has waited."""
    cid, now = clinic["id"], _now(clinic, now)
    rows = db.execute("""SELECT t.*, p.first_name, p.last_name, tw.name AS to_ward, fw.name AS from_ward FROM ward_transfers t
                         JOIN patients p ON p.id = t.patient_id AND p.clinic_id = t.clinic_id JOIN wards tw ON tw.id = t.to_ward_id
                         LEFT JOIN wards fw ON fw.id = t.from_ward_id
                         WHERE t.clinic_id = ? AND t.status = 'requested' ORDER BY t.requested_at, t.id""", (cid,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["name"] = f"{r['first_name']} {r['last_name']}"
        d["waiting_min"] = max(0, int((now - parse_dt(r["requested_at"])).total_seconds() // 60))
        out.append(d)
    return out


def for_visit(db, cid, visit_id):
    return db.execute("""SELECT t.*, tw.name AS to_ward, fw.name AS from_ward FROM ward_transfers t JOIN wards tw ON tw.id = t.to_ward_id
                         LEFT JOIN wards fw ON fw.id = t.from_ward_id WHERE t.clinic_id = ? AND t.visit_id = ? ORDER BY t.requested_at, t.id""",
                      (cid, visit_id)).fetchall()
