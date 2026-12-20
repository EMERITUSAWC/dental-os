"""Pharmacy lots and recalls (version 0.85).

The rules:
- A delivery of a medicine is received with a lot number. The lot is written once and never changed.
- Every dispense records which deliveries it drew from. It uses the same order as the stock ledger: earliest expiry first.
- A manager opens a recall against one lot of one stock item, with a reason. The screen then lists everyone who was given that lot.
  A dispense made before lots were tracked cannot be placed in a lot, so it is listed as "lot unknown" and must be checked by hand.
- While a recall is open, a dispense is refused if the stock it would take from is that lot. The recalled stock has to be taken off
  the shelf and written off through the ordinary stock screen. The ledger counts earliest expiry first, so if the recalled lot is not the
  earliest, do a stock count afterwards to bring the numbers back in line with the shelf.
- Clinical staff record what happened with each person: told, no answer, or brought it back. Only told or brought back counts as reached.
- A recall closes only when everyone on the list has been reached. Nothing is deleted.
No web framework here."""
from . import audit, permissions, stock as ST
from .timeutil import now_local

OUTCOMES = {"informed": "Told", "no_answer": "No answer", "returned": "Brought it back"}
REACHED = ("informed", "returned")


class RecallError(Exception):
    pass


def _stamp(clinic):
    return now_local(clinic["timezone"]).strftime("%Y-%m-%d %H:%M")


def _manager(user):
    return bool(user) and user["role"] == "manager"


# ------------------------------------------------------------------------------------------------------------------ lots
def receive(db, clinic, user_id, item_id, qty, lot, unit_cost_p=None, expires_on=None, note=None):
    """Receive a delivery with its lot number. Returns the stock move id."""
    lot = (lot or "").strip()[:60]
    if not lot:
        raise RecallError("Write the lot number from the box.")
    try:
        move_id = ST.move(db, clinic, user_id, item_id, "receive", qty, unit_cost_p=unit_cost_p, expires_on=expires_on, note=note)
    except ST.StockError as exc:
        raise RecallError(str(exc))
    db.execute("INSERT INTO pharm_lots(clinic_id, item_id, move_id, lot, added_at, added_by) VALUES (?,?,?,?,?,?)",
               (clinic["id"], item_id, move_id, lot, _stamp(clinic), user_id))
    audit.log(db, clinic["id"], user_id, "pharm.lot", "stock_item", item_id, f"lot {lot}, {qty} received")
    return move_id


def lot_of(db, cid, move_id):
    row = db.execute("SELECT lot FROM pharm_lots WHERE clinic_id = ? AND move_id = ?", (cid, move_id)).fetchone()
    return row["lot"] if row else None


def lots(db, cid, item_id):
    """What is left of each delivery, earliest expiry first, with its lot (None when no lot was written down) and whether a recall is open."""
    out = []
    for b in ST.batches(db, cid, item_id):
        lot = lot_of(db, cid, b["id"])
        out.append({"move_id": b["id"], "lot": lot, "qty": b["qty"], "expires_on": b["expires_on"],
                    "recalled": bool(lot and open_for(db, cid, item_id, lot))})
    return out


def plan(db, cid, item_id, qty):
    """[(delivery move id, quantity)] that a dispense of qty would draw, in the ledger's order."""
    need, out = qty, []
    for b in ST.batches(db, cid, item_id):
        if need <= 0:
            break
        take = min(b["qty"], need)
        out.append((b["id"], take))
        need -= take
    return out


def check_plan(db, cid, item_id, drawn):
    """Raise when any delivery in the plan belongs to a lot under recall."""
    for move_id, _qty in drawn:
        lot = lot_of(db, cid, move_id)
        if lot and open_for(db, cid, item_id, lot):
            raise RecallError(f"Lot {lot} of this medicine is under recall and is the next stock to be used. Take it off the shelf and write it off first.")


def record_draws(db, cid, dispense_id, drawn):
    for move_id, qty in drawn:
        db.execute("INSERT INTO pharm_draws(clinic_id, dispense_id, move_id, qty) VALUES (?,?,?,?)", (cid, dispense_id, move_id, qty))


def draws_for(db, cid, dispense_id):
    return db.execute("""SELECT COALESCE(l.lot, '') AS lot, d.qty, d.move_id FROM pharm_draws d
                         LEFT JOIN pharm_lots l ON l.move_id = d.move_id AND l.clinic_id = d.clinic_id
                         WHERE d.clinic_id = ? AND d.dispense_id = ? ORDER BY d.id""", (cid, dispense_id)).fetchall()


# ---------------------------------------------------------------------------------------------------------------- recalls
def get(db, cid, rid):
    return db.execute("""SELECT r.*, i.name AS item_name FROM pharm_recalls r JOIN stock_items i ON i.id = r.item_id
                         WHERE r.id = ? AND r.clinic_id = ?""", (rid, cid)).fetchone()


def open_for(db, cid, item_id, lot):
    return db.execute("SELECT * FROM pharm_recalls WHERE clinic_id = ? AND item_id = ? AND lot = ? AND status = 'open'", (cid, item_id, lot)).fetchone()


def recalls(db, cid, status=None):
    sql = "SELECT r.*, i.name AS item_name FROM pharm_recalls r JOIN stock_items i ON i.id = r.item_id WHERE r.clinic_id = ?"
    args = [cid]
    if status:
        sql += " AND r.status = ?"
        args.append(status)
    return db.execute(sql + " ORDER BY r.id DESC", args).fetchall()


def open_recall(db, clinic, user, item_id, lot, reason):
    cid = clinic["id"]
    if not _manager(user):
        raise RecallError("Only a manager can open a recall.")
    lot = (lot or "").strip()
    reason = (reason or "").strip()[:300]
    if not db.execute("SELECT 1 FROM pharm_lots WHERE clinic_id = ? AND item_id = ? AND lot = ?", (cid, item_id, lot)).fetchone():
        raise RecallError("No delivery of this medicine was received with that lot number.")
    if not reason:
        raise RecallError("Write why it is being recalled, for example the supplier's notice.")
    if open_for(db, cid, item_id, lot):
        raise RecallError("A recall is already open for that lot.")
    rid = db.execute("INSERT INTO pharm_recalls(clinic_id, item_id, lot, reason, status, opened_at, opened_by) VALUES (?,?,?,?, 'open', ?, ?)",
                     (cid, item_id, lot, reason, _stamp(clinic), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "pharm.recall_open", "pharm_recall", rid, f"lot {lot}")
    return rid


def _latest(db, cid, rid, did):
    row = db.execute("SELECT outcome FROM pharm_recall_actions WHERE clinic_id = ? AND recall_id = ? AND dispense_id = ? ORDER BY id DESC LIMIT 1",
                     (cid, rid, did)).fetchone()
    return row["outcome"] if row else None


def affected(db, cid, rid):
    """Everyone given the recalled lot, plus anyone given this medicine before lots were tracked (lot_known False). Returned items are left out."""
    r = get(db, cid, rid)
    if not r:
        return []
    rows = db.execute("""SELECT d.id AS dispense_id, d.patient_id, d.qty, d.dispensed_at, p.first_name, p.last_name, p.phone,
                                CASE WHEN EXISTS (SELECT 1 FROM pharm_draws w WHERE w.dispense_id = d.id) THEN 1 ELSE 0 END AS lot_known
                         FROM pharm_dispenses d JOIN patients p ON p.id = d.patient_id AND p.clinic_id = d.clinic_id
                         WHERE d.clinic_id = ? AND d.stock_item_id = ? AND d.status = 'dispensed' ORDER BY d.id""", (cid, r["item_id"])).fetchall()
    out = []
    for row in rows:
        row = dict(row)
        if row["lot_known"]:
            hit = any(d["lot"] == r["lot"] for d in draws_for(db, cid, row["dispense_id"]))
            if not hit:
                continue
        row["lot_known"] = bool(row["lot_known"])
        row["outcome"] = _latest(db, cid, rid, row["dispense_id"])
        out.append(row)
    return out


def record_action(db, clinic, user, rid, did, outcome, note):
    cid = clinic["id"]
    if not permissions.can_clinical(user):
        raise RecallError("Only clinical staff can record this.")
    r = get(db, cid, rid)
    if not r:
        raise RecallError("That recall was not found.")
    if r["status"] != "open":
        raise RecallError("That recall is closed.")
    if outcome not in OUTCOMES:
        raise RecallError("Pick what happened.")
    if did not in {a["dispense_id"] for a in affected(db, cid, rid)}:
        raise RecallError("That dispense is not part of this recall.")
    db.execute("INSERT INTO pharm_recall_actions(clinic_id, recall_id, dispense_id, outcome, note, done_at, done_by) VALUES (?,?,?,?,?,?,?)",
               (cid, rid, did, outcome, (note or "").strip()[:200] or None, _stamp(clinic), user["id"]))
    audit.log(db, cid, user["id"], "pharm.recall_action", "pharm_recall", rid, f"dispense {did}: {outcome}")


def outstanding(db, cid, rid):
    return [a for a in affected(db, cid, rid) if a["outcome"] not in REACHED]


def close(db, clinic, user, rid, note):
    cid = clinic["id"]
    if not _manager(user):
        raise RecallError("Only a manager can close a recall.")
    r = get(db, cid, rid)
    if not r or r["status"] != "open":
        raise RecallError("That recall is not open.")
    left = outstanding(db, cid, rid)
    if left:
        raise RecallError(f"{len(left)} {'person has' if len(left) == 1 else 'people have'} not been reached yet.")
    note = (note or "").strip()[:300]
    if not note:
        raise RecallError("Write a note on how it was dealt with, for the record.")
    db.execute("UPDATE pharm_recalls SET status = 'closed', closed_at = ?, closed_by = ?, close_note = ? WHERE id = ? AND clinic_id = ?",
               (_stamp(clinic), user["id"], note, rid, cid))
    audit.log(db, cid, user["id"], "pharm.recall_close", "pharm_recall", rid)
