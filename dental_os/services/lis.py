"""The laboratory module (version 0.76): a test catalogue, orders, specimens, results with reference-range flags, release, corrections.

What it keeps: each test the clinic offers (with its unit and its reference and critical ranges), each order for a patient with a
numbered line per test, the specimen, each result with a flag (normal, low, high, critical low, critical high, or plain text), the
person who released it, and any later correction.

The rules:
- An order is for a patient of this clinic and uses only this clinic's switched-on tests. Order numbers run per clinic (L-000001).
- A copy of each test's name, unit and ranges is taken when the order is placed, so changing the catalogue later never changes how an
  old result is read.
- No result until the specimen is collected. A number is checked (digits only, one decimal point, a decimal comma is accepted).
- The flag is worked out from the ranges, never typed. A value below the critical low or above the critical high is critical.
- An order is released by a dentist or manager once every line has a result. A released result is locked: it can only be corrected by a
  new line that keeps the original, with a reason. Critical results show on the lab screen until released.
- Nothing is deleted. Every step is in the activity log.

This is a record of results typed in by staff. It does not read results from laboratory machines, and it does not give clinical advice.
No web framework here."""
import re
from decimal import Decimal, InvalidOperation

from . import audit, lisqc, lisreagent
from .timeutil import now_local

STATUS = {"ordered": "Waiting for the specimen", "collected": "Waiting for results", "resulted": "Ready to release",
          "released": "Released", "cancelled": "Cancelled"}
FLAGS = {"normal": "Normal", "low": "Low", "high": "High", "critical_low": "Critical low", "critical_high": "Critical high"}
CODE = re.compile(r"^[A-Z0-9][A-Z0-9-]{0,19}$")
NUMBER = re.compile(r"^\d{1,7}(\.\d{1,4})?$")


class LisError(Exception):
    pass


def _stamp(clinic):
    return now_local(clinic["timezone"]).strftime("%Y-%m-%d %H:%M")


def _num(text, label, required=False):
    text = (text or "").strip().replace(",", ".")
    if not text:
        if required:
            raise LisError(f"Enter {label}.")
        return None
    if not NUMBER.match(text):
        raise LisError(f"{label[0].upper() + label[1:]} must be a number such as 12 or 7.5.")
    return text


# ------------------------------------------------------------------------------------------------------------ catalogue
def tests(db, cid, active_only=False):
    sql = "SELECT * FROM lis_tests WHERE clinic_id = ?" + (" AND active = 1" if active_only else "") + " ORDER BY name, id"
    return db.execute(sql, (cid,)).fetchall()


def get_test(db, cid, tid):
    return db.execute("SELECT * FROM lis_tests WHERE id = ? AND clinic_id = ?", (tid, cid)).fetchone()


def save_test(db, clinic, user_id, code, name, unit, ref_low, ref_high, crit_low, crit_high, tid=None, active=True):
    code = (code or "").strip().upper()
    name = (name or "").strip()[:80]
    unit = (unit or "").strip()[:20]
    if not CODE.match(code):
        raise LisError("Give the test a short code of letters, numbers and dashes, for example HB.")
    if not name:
        raise LisError("Give the test a name.")
    lo, hi = _num(ref_low, "the lowest normal value"), _num(ref_high, "the highest normal value")
    cl, ch = _num(crit_low, "the critical low value"), _num(crit_high, "the critical high value")
    d = {k: (Decimal(v) if v is not None else None) for k, v in (("lo", lo), ("hi", hi), ("cl", cl), ("ch", ch))}
    if d["lo"] is not None and d["hi"] is not None and d["lo"] >= d["hi"]:
        raise LisError("The lowest normal value must be less than the highest.")
    if d["cl"] is not None and (d["lo"] is None or d["cl"] >= d["lo"]):
        raise LisError("The critical low value must be below the lowest normal value.")
    if d["ch"] is not None and (d["hi"] is None or d["ch"] <= d["hi"]):
        raise LisError("The critical high value must be above the highest normal value.")
    if tid is not None and not get_test(db, clinic["id"], tid):
        raise LisError("That test was not found.")
    clash = db.execute("SELECT id FROM lis_tests WHERE clinic_id = ? AND code = ? AND id != ?", (clinic["id"], code, tid or 0)).fetchone()
    if clash:
        raise LisError("Another test already uses that code.")
    if tid:
        db.execute("UPDATE lis_tests SET code = ?, name = ?, unit = ?, ref_low = ?, ref_high = ?, crit_low = ?, crit_high = ?, active = ? "
                   "WHERE id = ? AND clinic_id = ?", (code, name, unit, lo, hi, cl, ch, 1 if active else 0, tid, clinic["id"]))
    else:
        tid = db.execute("INSERT INTO lis_tests(clinic_id, code, name, unit, ref_low, ref_high, crit_low, crit_high, active) VALUES (?,?,?,?,?,?,?,?,?)",
                         (clinic["id"], code, name, unit, lo, hi, cl, ch, 1 if active else 0)).lastrowid
    audit.log(db, clinic["id"], user_id, "lis.test", "lis_test", tid)
    return tid


# --------------------------------------------------------------------------------------------------------------- orders
def get_order(db, cid, oid):
    return db.execute("SELECT * FROM lis_orders WHERE id = ? AND clinic_id = ?", (oid, cid)).fetchone()


def place_order(db, clinic, user_id, patient_id, test_ids, note=None):
    cid = clinic["id"]
    if not db.execute("SELECT 1 FROM patients WHERE id = ? AND clinic_id = ?", (patient_id, cid)).fetchone():
        raise LisError("That patient was not found.")
    wanted = []
    for t in test_ids or []:
        if t not in wanted:
            wanted.append(t)
    if not wanted:
        raise LisError("Pick at least one test.")
    rows = []
    for t in wanted:
        row = get_test(db, cid, t)
        if not row or not row["active"]:
            raise LisError("One of those tests is not available.")
        rows.append(row)
    last = db.execute("SELECT order_no FROM lis_orders WHERE clinic_id = ? ORDER BY id DESC LIMIT 1", (cid,)).fetchone()
    seq = int(last["order_no"].split("-")[1]) + 1 if last else 1
    oid = db.execute("INSERT INTO lis_orders(clinic_id, order_no, patient_id, ordered_by, ordered_at, note, status) VALUES (?,?,?,?,?,?, 'ordered')",
                     (cid, f"L-{seq:06d}", patient_id, user_id, _stamp(clinic), (note or "").strip()[:300] or None)).lastrowid
    for r in rows:
        db.execute("INSERT INTO lis_order_items(clinic_id, order_id, test_id, name, unit, ref_low, ref_high, crit_low, crit_high) VALUES (?,?,?,?,?,?,?,?,?)",
                   (cid, oid, r["id"], r["name"], r["unit"], r["ref_low"], r["ref_high"], r["crit_low"], r["crit_high"]))
    audit.log(db, cid, user_id, "lis.order", "lis_order", oid)
    return oid


def items(db, cid, oid):
    return db.execute("SELECT * FROM lis_order_items WHERE order_id = ? AND clinic_id = ? ORDER BY id", (oid, cid)).fetchall()


def _need(db, clinic, oid, statuses, message):
    order = get_order(db, clinic["id"], oid)
    if not order:
        raise LisError("That order was not found.")
    if order["status"] not in statuses:
        raise LisError(message)
    return order


def find_by_barcode(db, cid, text):
    """The order whose label was scanned or typed, or None. The barcode holds only the order number, never anything about the patient."""
    code = (text or "").strip().upper()
    if not code:
        return None
    return db.execute("SELECT * FROM lis_orders WHERE clinic_id = ? AND order_no = ?", (cid, code)).fetchone()


def collect(db, clinic, user_id, oid, specimen, scanned=None):
    order = _need(db, clinic, oid, ("ordered",), "The specimen for this order has already been collected, or the order is closed.")
    if (scanned or "").strip() and scanned.strip().upper() != order["order_no"]:
        raise LisError("The label that was scanned belongs to a different order. Check that you have the right tube before collecting.")
    specimen = (specimen or "").strip()[:100]
    if not specimen:
        raise LisError("Write what the specimen is, for example blood in an EDTA tube.")
    db.execute("UPDATE lis_orders SET status = 'collected', specimen = ?, collected_at = ?, collected_by = ? WHERE id = ? AND clinic_id = ?",
               (specimen, _stamp(clinic), user_id, oid, clinic["id"]))
    audit.log(db, clinic["id"], user_id, "lis.collect", "lis_order", oid)


def flag_for(value, item):
    """The flag for one value against the ranges kept on the order line. No ranges means plain text."""
    if item["ref_low"] is None and item["ref_high"] is None:
        return "text"
    v = Decimal(value)
    if item["crit_low"] is not None and v < Decimal(item["crit_low"]):
        return "critical_low"
    if item["crit_high"] is not None and v > Decimal(item["crit_high"]):
        return "critical_high"
    if item["ref_low"] is not None and v < Decimal(item["ref_low"]):
        return "low"
    if item["ref_high"] is not None and v > Decimal(item["ref_high"]):
        return "high"
    return "normal"


def _clean_value(value, item):
    if item["ref_low"] is None and item["ref_high"] is None:
        text = (value or "").strip()[:200]
        if not text:
            raise LisError("Enter the result.")
        return text
    return _num(value, "the result as a number", required=True)


def _item(db, clinic, item_id):
    row = db.execute("SELECT * FROM lis_order_items WHERE id = ? AND clinic_id = ?", (item_id, clinic["id"])).fetchone()
    if not row:
        raise LisError("That test line was not found.")
    return row


def record_result(db, clinic, user_id, item_id, value):
    item = _item(db, clinic, item_id)
    _need(db, clinic, item["order_id"], ("collected", "resulted"), "Results can be entered only after the specimen is collected and before release.")
    held = lisqc.hold_reason(db, clinic, item["test_id"]) or lisreagent.hold_reason(db, clinic, item["test_id"])
    if held:
        raise LisError(held)
    clean = _clean_value(value, item)
    flag = flag_for(clean, item)
    db.execute("UPDATE lis_order_items SET result_value = ?, flag = ?, resulted_at = ?, resulted_by = ? WHERE id = ? AND clinic_id = ?",
               (clean, flag, _stamp(clinic), user_id, item_id, clinic["id"]))
    left = db.execute("SELECT COUNT(*) FROM lis_order_items WHERE order_id = ? AND result_value IS NULL", (item["order_id"],)).fetchone()[0]
    db.execute("UPDATE lis_orders SET status = ? WHERE id = ? AND clinic_id = ?", ("resulted" if left == 0 else "collected", item["order_id"], clinic["id"]))
    lisreagent.note_lot_used(db, clinic, item_id, item["test_id"])
    audit.log(db, clinic["id"], user_id, "lis.result", "lis_order_item", item_id)


def release(db, clinic, user_id, oid):
    _need(db, clinic, oid, ("resulted",), "An order can be released only when every test has a result, and only once.")
    db.execute("UPDATE lis_orders SET status = 'released', released_at = ?, released_by = ? WHERE id = ? AND clinic_id = ?",
               (_stamp(clinic), user_id, oid, clinic["id"]))
    audit.log(db, clinic["id"], user_id, "lis.release", "lis_order", oid)


def cancel(db, clinic, user_id, oid, reason):
    _need(db, clinic, oid, ("ordered", "collected", "resulted"), "A released or cancelled order cannot be cancelled.")
    reason = (reason or "").strip()[:200]
    if not reason:
        raise LisError("Say why the order is cancelled.")
    db.execute("UPDATE lis_orders SET status = 'cancelled', cancel_reason = ?, cancelled_at = ? WHERE id = ? AND clinic_id = ?",
               (reason, _stamp(clinic), oid, clinic["id"]))
    audit.log(db, clinic["id"], user_id, "lis.cancel", "lis_order", oid)


def correct_result(db, clinic, user_id, item_id, value, reason):
    item = _item(db, clinic, item_id)
    _need(db, clinic, item["order_id"], ("released",), "Only a released result is corrected this way. Before release, enter the result again.")
    reason = (reason or "").strip()[:200]
    if not reason:
        raise LisError("Say why the result is corrected.")
    clean = _clean_value(value, item)
    db.execute("INSERT INTO lis_corrections(clinic_id, item_id, value, flag, reason, by_user, at) VALUES (?,?,?,?,?,?,?)",
               (clinic["id"], item_id, clean, flag_for(clean, item), reason, user_id, _stamp(clinic)))
    audit.log(db, clinic["id"], user_id, "lis.correct", "lis_order_item", item_id)


def effective(db, cid, oid):
    """What each line says now: the latest correction if there is one, else the original. The original is always kept."""
    out = []
    for it in items(db, cid, oid):
        c = db.execute("SELECT * FROM lis_corrections WHERE item_id = ? AND clinic_id = ? ORDER BY id DESC LIMIT 1", (it["id"], cid)).fetchone()
        out.append({"id": it["id"], "name": it["name"], "unit": it["unit"], "ref_low": it["ref_low"], "ref_high": it["ref_high"],
                    "value": c["value"] if c else it["result_value"], "flag": c["flag"] if c else it["flag"], "corrected": bool(c),
                    "original": it["result_value"], "reason": c["reason"] if c else None})
    return out


# ---------------------------------------------------------------------------------------------------------------- lists
def orders(db, cid, status=None, patient_id=None, limit=100):
    sql = ("SELECT o.*, p.first_name, p.last_name FROM lis_orders o JOIN patients p ON p.id = o.patient_id AND p.clinic_id = o.clinic_id "
           "WHERE o.clinic_id = ?")
    args = [cid]
    if status:
        sql += " AND o.status = ?"
        args.append(status)
    if patient_id:
        sql += " AND o.patient_id = ?"
        args.append(patient_id)
    sql += " ORDER BY o.id DESC LIMIT ?"
    args.append(limit)
    return db.execute(sql, args).fetchall()


def attention(db, cid):
    def n(sql, *a):
        return db.execute(sql, (cid,) + a).fetchone()[0]
    qc = lisqc.attention(db, {"id": cid, "timezone": db.execute("SELECT timezone FROM clinics WHERE id = ?", (cid,)).fetchone()["timezone"]})
    rg = lisreagent.attention(db, {"id": cid, "timezone": db.execute("SELECT timezone FROM clinics WHERE id = ?", (cid,)).fetchone()["timezone"]})
    return {"reagent_expired": rg["expired"], "reagent_soon": rg["soon"], "calibration_bad": rg["calibration_bad"],
            "qc_failed": qc["failed"], "qc_due": qc["due"], "to_collect": n("SELECT COUNT(*) FROM lis_orders WHERE clinic_id = ? AND status = 'ordered'"),
            "to_result": n("SELECT COUNT(*) FROM lis_orders WHERE clinic_id = ? AND status = 'collected'"),
            "to_release": n("SELECT COUNT(*) FROM lis_orders WHERE clinic_id = ? AND status = 'resulted'"),
            "critical": n("SELECT COUNT(*) FROM lis_order_items i JOIN lis_orders o ON o.id = i.order_id WHERE i.clinic_id = ? "
                          "AND i.flag IN ('critical_low','critical_high') AND o.status IN ('collected','resulted')")}
