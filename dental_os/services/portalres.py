"""Results on the patient's private link (version 0.79).

A lab order shows there only after it is released AND a dentist or manager shares it. Sharing can be withdrawn with a reason, and the
patient then no longer sees it. Dispensed medicines show automatically, except ones that were returned. The page shows the patient's own
rows only; every query here is scoped by clinic and patient."""
from . import audit, lis as L
from .timeutil import now_local


class PortalError(Exception):
    pass


def _stamp(clinic):
    return now_local(clinic["timezone"]).strftime("%Y-%m-%d %H:%M")


def _active(db, cid, oid):
    return db.execute("SELECT * FROM lis_shares WHERE clinic_id = ? AND order_id = ? AND withdrawn_at IS NULL ORDER BY id DESC LIMIT 1", (cid, oid)).fetchone()


def active_share(db, cid, oid):
    return _active(db, cid, oid)


def share(db, clinic, user_id, oid):
    cid = clinic["id"]
    order = L.get_order(db, cid, oid)
    if not order:
        raise PortalError("That order was not found.")
    if order["status"] != "released":
        raise PortalError("Only a released order can be shared with the patient.")
    if _active(db, cid, oid):
        raise PortalError("That order is already shared with the patient.")
    sid = db.execute("INSERT INTO lis_shares(clinic_id, order_id, shared_at, shared_by) VALUES (?,?,?,?)", (cid, oid, _stamp(clinic), user_id)).lastrowid
    audit.log(db, cid, user_id, "lis.share", "lis_order", oid)
    return sid


def withdraw(db, clinic, user_id, oid, reason):
    cid = clinic["id"]
    row = _active(db, cid, oid) if L.get_order(db, cid, oid) else None
    if not row:
        raise PortalError("That order is not shared with the patient.")
    reason = (reason or "").strip()[:200]
    if not reason:
        raise PortalError("Say why the result is being withdrawn.")
    db.execute("UPDATE lis_shares SET withdrawn_at = ?, withdrawn_by = ?, withdraw_reason = ? WHERE id = ? AND clinic_id = ?",
               (_stamp(clinic), user_id, reason, row["id"], cid))
    audit.log(db, cid, user_id, "lis.unshare", "lis_order", oid)


def shared_orders(db, cid, pid):
    """Orders this patient may see, newest first, each with its lines as they read now (corrections applied)."""
    out = []
    for o in db.execute("""SELECT o.*, s.shared_at FROM lis_orders o JOIN lis_shares s ON s.order_id = o.id AND s.clinic_id = o.clinic_id AND s.withdrawn_at IS NULL
                           WHERE o.clinic_id = ? AND o.patient_id = ? AND o.status = 'released' ORDER BY o.id DESC LIMIT 30""", (cid, pid)).fetchall():
        out.append({"order": o, "lines": L.effective(db, cid, o["id"])})
    return out


def medicines(db, cid, pid):
    return db.execute("""SELECT d.id, d.qty, substr(d.dispensed_at, 1, 10) AS day, i.name, i.strength, i.form, i.dose, i.days
                         FROM pharm_dispenses d JOIN prescription_items i ON i.id = d.prescription_item_id AND i.clinic_id = d.clinic_id
                         WHERE d.clinic_id = ? AND d.patient_id = ? AND d.status = 'dispensed' ORDER BY d.id DESC LIMIT 30""", (cid, pid)).fetchall()


def has_any(db, cid, pid):
    return bool(shared_orders(db, cid, pid) or medicines(db, cid, pid))
