"""The pharmacy module (version 0.77): dispensing medicines against issued prescriptions, from the clinic's stock.

The rules:
- A medicine on the clinic's drug list is linked to one stock item. Dispensing takes stock off that item, so the stock trail
  (services/stock.py) is the record of what is on the shelf.
- Only an issued prescription can be dispensed, only by clinical staff, and never more in total than was prescribed (when the
  prescribed quantity starts with a number).
- Stock that expired is refused. Stock that expires first is counted as used first, so the earliest batch must be in date.
- The patient's allergy and interaction checks run again at the counter. A stop warning needs a written reason to go ahead.
- A controlled drug needs a second member of clinical staff, from this clinic, who is not the person dispensing.
- A dispense is never edited or deleted (the database refuses it). A mistake is returned by a dentist or manager with a reason,
  and sealed, unopened stock may go back on the shelf.
No web framework here."""
import re

from . import audit, permissions, pharmrecall as RC, prescriptions as RX, stock as ST
from .timeutil import now_local

STATUS = {"dispensed": "Dispensed", "returned": "Returned"}


class PharmError(Exception):
    pass


def _stamp(clinic):
    return now_local(clinic["timezone"]).strftime("%Y-%m-%d %H:%M")


def _today(clinic):
    return now_local(clinic["timezone"]).date().isoformat()


def prescribed_qty(text):
    """The number at the start of a quantity such as '15 capsules', or None when there is no number."""
    m = re.match(r"\s*(\d{1,6})\b", text or "")
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------------------------------------------------------- links
def links(db, cid):
    return db.execute("""SELECT l.*, d.name AS drug_name, d.strength, d.form, s.name AS stock_name FROM pharm_links l
                         JOIN drugs d ON d.id = l.drug_id AND d.clinic_id = l.clinic_id
                         JOIN stock_items s ON s.id = l.stock_item_id AND s.clinic_id = l.clinic_id
                         WHERE l.clinic_id = ? ORDER BY d.name, d.strength""", (cid,)).fetchall()


def link(db, clinic, user_id, drug_id, stock_item_id):
    cid = clinic["id"]
    if not RX.get_drug(db, cid, drug_id):
        raise PharmError("Pick a medicine from the clinic's list.")
    if not ST.get_item(db, cid, stock_item_id):
        raise PharmError("Pick one of the clinic's stock items.")
    db.execute("DELETE FROM pharm_links WHERE clinic_id = ? AND drug_id = ?", (cid, drug_id))
    db.execute("INSERT INTO pharm_links(clinic_id, drug_id, stock_item_id) VALUES (?,?,?)", (cid, drug_id, stock_item_id))
    audit.log(db, cid, user_id, "pharm.link", "drug", drug_id, f"stock item {stock_item_id}")


def unlink(db, clinic, user_id, drug_id):
    db.execute("DELETE FROM pharm_links WHERE clinic_id = ? AND drug_id = ?", (clinic["id"], drug_id))
    audit.log(db, clinic["id"], user_id, "pharm.unlink", "drug", drug_id)


# ------------------------------------------------------------------------------------------------------------ the counter
def rx_item(db, cid, item_id):
    """A prescription line with its prescription's patient and status, or None. Always clinic-scoped."""
    return db.execute("""SELECT pi.*, r.patient_id, r.status AS rx_status, r.issued_on, r.id AS rx_id FROM prescription_items pi
                         JOIN prescriptions r ON r.id = pi.prescription_id AND r.clinic_id = pi.clinic_id
                         WHERE pi.id = ? AND pi.clinic_id = ?""", (item_id, cid)).fetchone()


def given(db, cid, item_id):
    return db.execute("SELECT COALESCE(SUM(qty), 0) FROM pharm_dispenses WHERE clinic_id = ? AND prescription_item_id = ? AND status = 'dispensed'",
                      (cid, item_id)).fetchone()[0]


def remaining(db, cid, item_id):
    """How many may still be dispensed, or None when the prescribed quantity has no number in it."""
    item = rx_item(db, cid, item_id)
    want = prescribed_qty(item["quantity"]) if item else None
    return None if want is None else max(want - given(db, cid, item_id), 0)


def _witness(db, clinic, user, witness_id):
    if not witness_id:
        raise PharmError("A controlled drug needs a second member of staff to check it. Pick who checked it.")
    if witness_id == user["id"]:
        raise PharmError("The person who checks must be someone other than the person dispensing.")
    w = db.execute("SELECT * FROM users WHERE id = ? AND clinic_id = ? AND active = 1", (witness_id, clinic["id"])).fetchone()
    if not w or not permissions.can_clinical(w):
        raise PharmError("The person who checks must be an active dentist, assistant or manager of this clinic.")
    return w["id"]


def _check_dates(db, clinic, stock_item_id, qty):
    today, need = _today(clinic), qty
    for b in ST.batches(db, clinic["id"], stock_item_id):
        if need <= 0:
            break
        if b["expires_on"] and b["expires_on"] < today:
            raise PharmError(f"The next stock to be used expired on {b['expires_on']}. Remove it from the shelf first.")
        need -= b["qty"]


def dispense(db, clinic, user, rx_item_id, qty, witness_id=None, note=None, override_reason=None):
    cid = clinic["id"]
    if not permissions.can_clinical(user):
        raise PharmError("Only a dentist, assistant or manager can dispense.")
    if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
        raise PharmError("Enter how many to dispense, as a whole number.")
    item = rx_item(db, cid, rx_item_id)
    if not item:
        raise PharmError("That prescription line was not found.")
    if item["rx_status"] != "issued":
        raise PharmError("That prescription has been cancelled.")
    lk = db.execute("SELECT * FROM pharm_links WHERE clinic_id = ? AND drug_id = ?", (cid, item["drug_id"])).fetchone() if item["drug_id"] else None
    if not lk:
        raise PharmError("This medicine is not linked to a stock item yet. A manager links it under Pharmacy, Stock links.")
    note = (note or "").strip()[:200] or None
    left = remaining(db, cid, rx_item_id)
    if left is None:
        if not note:
            raise PharmError("The prescribed quantity has no number in it. Write in the note how many were prescribed.")
    elif qty > left:
        raise PharmError(f"Only {left} left to dispense on this prescription.")
    drug = RX.get_drug(db, cid, item["drug_id"])
    override = (override_reason or "").strip()[:300] or None
    if drug and any(w["level"] == "stop" for w in RX.checks(db, cid, item["patient_id"], [drug])) and not override:
        raise PharmError("A safety warning applies to this patient and medicine. Write why it is right to go ahead, or do not dispense.")
    witness = _witness(db, clinic, user, witness_id) if item["controlled"] else None
    _check_dates(db, clinic, lk["stock_item_id"], qty)
    drawn = RC.plan(db, cid, lk["stock_item_id"], qty)
    try:
        RC.check_plan(db, cid, lk["stock_item_id"], drawn)
    except RC.RecallError as exc:
        raise PharmError(str(exc))
    try:
        move_id = ST.move(db, clinic, user["id"], lk["stock_item_id"], "use", qty,
                          note=f"Dispensed to patient {item['patient_id']}, prescription {item['rx_id']}")
    except ST.StockError as exc:
        raise PharmError(str(exc))
    did = db.execute("""INSERT INTO pharm_dispenses(clinic_id, patient_id, prescription_id, prescription_item_id, stock_item_id, qty, status,
                        dispensed_by, dispensed_at, witness_id, move_id, note, override_reason)
                        VALUES (?,?,?,?,?,?,'dispensed',?,?,?,?,?,?)""",
                     (cid, item["patient_id"], item["rx_id"], rx_item_id, lk["stock_item_id"], qty, user["id"], _stamp(clinic), witness,
                      move_id, note, override)).lastrowid
    RC.record_draws(db, cid, did, drawn)
    audit.log(db, cid, user["id"], "pharm.dispense", "pharm_dispense", did, f"{qty} x {item['name']}" + (", warning overridden" if override else ""))
    return did


def get(db, cid, did):
    return db.execute("SELECT * FROM pharm_dispenses WHERE id = ? AND clinic_id = ?", (did, cid)).fetchone()


def label(db, cid, did):
    """Plain text for the medicine's label."""
    d = get(db, cid, did)
    if not d:
        raise PharmError("That dispense was not found.")
    item = db.execute("SELECT * FROM prescription_items WHERE id = ? AND clinic_id = ?", (d["prescription_item_id"], cid)).fetchone()
    p = db.execute("SELECT * FROM patients WHERE id = ? AND clinic_id = ?", (d["patient_id"], cid)).fetchone()
    clinic = db.execute("SELECT * FROM clinics WHERE id = ?", (cid,)).fetchone()
    name = " ".join(x for x in (item["name"], item["strength"], item["form"]) if x)
    return "\n".join([f"{p['first_name']} {p['last_name']}", name, f"Quantity: {d['qty']}", item["dose"],
                      (f"For {item['days']} days" if item["days"] else ""), f"Dispensed {d['dispensed_at'][:10]} by {clinic['name']}"]).replace("\n\n", "\n")


def return_dispense(db, clinic, user, did, reason, restock):
    cid = clinic["id"]
    if not permissions.can_sign(user):
        raise PharmError("Only a dentist or a manager can record a return.")
    d = get(db, cid, did)
    if not d:
        raise PharmError("That dispense was not found.")
    if d["status"] != "dispensed":
        raise PharmError("That has already been returned.")
    reason = (reason or "").strip()[:200]
    if not reason:
        raise PharmError("Say why it is being returned.")
    move_id = None
    if restock:
        try:
            move_id = ST.move(db, clinic, user["id"], d["stock_item_id"], "adjust", d["qty"], note=f"Returned unopened: {reason}"[:200])
        except ST.StockError as exc:
            raise PharmError(str(exc))
    db.execute("""UPDATE pharm_dispenses SET status = 'returned', returned_by = ?, returned_at = ?, return_reason = ?, restocked = ?, return_move_id = ?
                  WHERE id = ? AND clinic_id = ?""", (user["id"], _stamp(clinic), reason, 1 if restock else 0, move_id, did, cid))
    audit.log(db, cid, user["id"], "pharm.return", "pharm_dispense", did, "restocked" if restock else "not restocked")


# ---------------------------------------------------------------------------------------------------------------- lists
def for_patient(db, cid, pid):
    return db.execute("SELECT * FROM pharm_dispenses WHERE clinic_id = ? AND patient_id = ? ORDER BY id DESC", (cid, pid)).fetchall()


def queue(db, cid, limit=200):
    """Issued prescriptions that still have something to dispense."""
    rows = db.execute("""SELECT r.id AS prescription_id, r.issued_on, p.first_name, p.last_name FROM prescriptions r
                         JOIN patients p ON p.id = r.patient_id AND p.clinic_id = r.clinic_id
                         WHERE r.clinic_id = ? AND r.status = 'issued' ORDER BY r.id DESC LIMIT ?""", (cid, limit)).fetchall()
    out = []
    for r in rows:
        todo = 0
        for it in RX.items(db, r["prescription_id"]):
            left = remaining(db, cid, it["id"])
            if left is None:
                todo += 0 if given(db, cid, it["id"]) else 1
            elif left > 0:
                todo += 1
        if todo:
            out.append({**dict(r), "todo": todo})
    return out


def attention(db, clinic):
    linked = {r["stock_item_id"] for r in db.execute("SELECT stock_item_id FROM pharm_links WHERE clinic_id = ?", (clinic["id"],))}
    soon = [e for e in ST.expiring(db, clinic, days=30) if e["item"]["id"] in linked]
    return {"waiting": len(queue(db, clinic["id"])), "expiring": len(soon), "expired": sum(1 for e in soon if e["expired"]),
            "low": len(low_stock(db, clinic)), "recalls": len(RC.recalls(db, clinic["id"], "open"))}


def alerts(db, clinic):
    """The numbers for the Pharmacy badge in the top bar: medicines with expired stock, medicines at or below their reorder level,
    and open recalls. Only medicines linked to stock count. Soon-to-expire stock is not here: it is a plan, not something to do now."""
    cid = clinic["id"]
    linked = {r["stock_item_id"] for r in db.execute("SELECT stock_item_id FROM pharm_links WHERE clinic_id = ?", (cid,))}
    expired = low = 0
    if linked:
        for row in ST.items(db, clinic):
            if row["item"]["id"] in linked:
                expired += 1 if row["expired"] else 0
                low += 1 if row["low"] else 0
    recalls = len(RC.recalls(db, cid, "open"))
    return {"expired": expired, "low": low, "recalls": recalls, "total": expired + low + recalls}


def low_stock(db, clinic):
    """Stock items linked to a medicine that are at or below their reorder level."""
    linked = {r["stock_item_id"] for r in db.execute("SELECT stock_item_id FROM pharm_links WHERE clinic_id = ?", (clinic["id"],))}
    return [r for r in ST.items(db, clinic) if r["low"] and r["item"]["id"] in linked]
