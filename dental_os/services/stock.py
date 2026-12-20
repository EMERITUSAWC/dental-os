"""Stock of materials and consumables. The level is the sum of the moves, so there is always a trail. Stock that expires first
is counted as used first (the usual way materials are used), which tells us how much is left of each batch and what has expired.

From version 0.107 a delivery can carry the supplier's batch number, and a move can be taken from one batch (from_move_id points at the delivery).
Such a move counts against that batch only; every other move going out is still counted soonest expiry first. Medicines are handed over from
batches that are in date and not recalled (take), a batch can be written off whole, a manager can recall a batch, and the recall list shows
who received it."""
from datetime import timedelta

from . import audit
from .timeutil import now_local, parse_date

KINDS = {"receive": "Received", "use": "Used", "waste": "Wasted or broken", "adjust": "Corrected", "count": "Stock count"}
UNITS = ["each", "box", "pack", "bottle", "tube", "syringe", "cartridge", "pair", "roll", "kit", "litre", "gram"]
CATEGORIES = ["General", "Anaesthetic", "Restorative", "Impression and lab", "Endodontic", "Surgical", "Hygiene",
              "Infection control", "Disposables", "Imaging", "Office"]


class StockError(Exception):
    pass


def _today(clinic):
    return now_local(clinic["timezone"]).date()


def _text(value, limit, what, required=False):
    value = (value or "").strip()
    if required and not value:
        raise StockError(f"Enter {what}.")
    if len(value) > limit:
        raise StockError(f"{what[0].upper()}{what[1:]} is too long (up to {limit} characters).")
    return value or None


def _begin(db):
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")


# ---------------------------------------------------------------- suppliers and items
def save_supplier(db, clinic, user_id, supplier_id, name, phone=None, email=None, notes=None, active=True):
    cid = clinic["id"]
    name = _text(name, 80, "the supplier's name", required=True)
    phone, email, notes = _text(phone, 40, "the phone number"), _text(email, 120, "the email"), _text(notes, 500, "the notes")
    if email and "@" not in email:
        raise StockError("That email address does not look right.")
    if supplier_id:
        if not db.execute("SELECT 1 FROM suppliers WHERE id=? AND clinic_id=?", (supplier_id, cid)).fetchone():
            raise LookupError("supplier")
        db.execute("UPDATE suppliers SET name=?, phone=?, email=?, notes=?, active=? WHERE id=? AND clinic_id=?",
                   (name, phone, email, notes, 1 if active else 0, supplier_id, cid))
    else:
        supplier_id = db.execute("INSERT INTO suppliers(clinic_id, name, phone, email, notes) VALUES (?,?,?,?,?)",
                                 (cid, name, phone, email, notes)).lastrowid
    audit.log(db, cid, user_id, "stock.supplier.save", "supplier", supplier_id)
    return supplier_id


def suppliers(db, cid, active_only=False):
    return db.execute("SELECT * FROM suppliers WHERE clinic_id=? " + ("AND active=1 " if active_only else "") + "ORDER BY active DESC, name",
                      (cid,)).fetchall()


def save_item(db, clinic, user_id, item_id, name, sku=None, unit="each", category="General", supplier_id=None, reorder_level=0,
              reorder_qty=0, cost_p=0, location=None, active=True):
    cid = clinic["id"]
    name = _text(name, 100, "the item's name", required=True)
    sku, location = _text(sku, 60, "the code"), _text(location, 60, "the location")
    unit = _text(unit, 20, "the unit", required=True)
    category = _text(category, 40, "the category") or "General"
    if min(reorder_level, reorder_qty, cost_p) < 0:
        raise StockError("Levels and costs cannot be negative.")
    if supplier_id and not db.execute("SELECT 1 FROM suppliers WHERE id=? AND clinic_id=?", (supplier_id, cid)).fetchone():
        raise StockError("Pick one of your suppliers.")
    if item_id:
        if not db.execute("SELECT 1 FROM stock_items WHERE id=? AND clinic_id=?", (item_id, cid)).fetchone():
            raise LookupError("item")
        db.execute("""UPDATE stock_items SET name=?, sku=?, unit=?, category=?, supplier_id=?, reorder_level=?, reorder_qty=?, cost_p=?,
                      location=?, active=? WHERE id=? AND clinic_id=?""",
                   (name, sku, unit, category, supplier_id or None, reorder_level, reorder_qty, cost_p, location, 1 if active else 0, item_id, cid))
    else:
        item_id = db.execute(
            """INSERT INTO stock_items(clinic_id, name, sku, unit, category, supplier_id, reorder_level, reorder_qty, cost_p, location)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (cid, name, sku, unit, category, supplier_id or None, reorder_level, reorder_qty, cost_p, location)).lastrowid
    audit.log(db, cid, user_id, "stock.item.save", "stock_item", item_id)
    return item_id


def get_item(db, cid, item_id):
    return db.execute("""SELECT i.*, s.name AS supplier_name FROM stock_items i LEFT JOIN suppliers s ON s.id = i.supplier_id
                         WHERE i.id = ? AND i.clinic_id = ?""", (item_id, cid)).fetchone()


def level(db, cid, item_id):
    return db.execute("SELECT COALESCE(SUM(qty),0) FROM stock_moves WHERE clinic_id=? AND item_id=?", (cid, item_id)).fetchone()[0]


# ---------------------------------------------------------------- moves
def move(db, clinic, user_id, item_id, kind, qty, unit_cost_p=None, expires_on=None, note=None, moved_on=None, batch_no=None, from_move_id=None):
    """Record stock coming in, going out, or being corrected. Returns the move id, or None when a count matched exactly.
    batch_no goes with a delivery. from_move_id takes a use, a waste or a correction from (or back to) one delivery."""
    cid = clinic["id"]
    if kind not in KINDS:
        raise StockError("Pick what happened.")
    if not isinstance(qty, int) or isinstance(qty, bool):
        raise StockError("Enter a whole number.")
    note = _text(note, 200, "the note")
    batch_no = _batch_no(batch_no)
    if batch_no and kind != "receive":
        raise StockError("A batch number goes with stock coming in.")
    if from_move_id is not None and kind not in ("use", "waste", "adjust"):
        raise StockError("Only stock used, wasted or corrected can be taken from one batch.")
    today = _today(clinic)
    try:
        day = parse_date(moved_on).isoformat() if moved_on else today.isoformat()
    except ValueError:
        raise StockError("The date must look like 2026-11-30.")
    if day > today.isoformat():
        raise StockError("The date cannot be in the future.")
    _begin(db)
    item = get_item(db, cid, item_id)
    if not item:
        raise LookupError("item")
    if not item["active"]:
        raise StockError("That item is switched off. Switch it on first.")
    have = level(db, cid, item_id)
    expiry = None
    cost = item["cost_p"]
    if kind == "receive":
        if qty <= 0:
            raise StockError("Enter how many came in.")
        if expires_on:
            try:
                expiry = parse_date(expires_on).isoformat()
            except ValueError:
                raise StockError("The expiry date must look like 2026-11-30.")
            if expiry < today.isoformat():
                raise StockError("That stock has already expired.")
        if unit_cost_p is not None:
            if unit_cost_p < 0:
                raise StockError("The cost cannot be negative.")
            cost = unit_cost_p
            db.execute("UPDATE stock_items SET cost_p=? WHERE id=? AND clinic_id=?", (cost, item_id, cid))
        delta = qty
    elif kind in ("use", "waste"):
        if qty <= 0:
            raise StockError("Enter how many were used.")
        delta = -qty
    elif kind == "adjust":
        if qty == 0:
            raise StockError("Enter how many to add (+) or take away (-).")
        if not note:
            raise StockError("Say why the level is being corrected.")
        delta = qty
    else:   # count: qty is what was actually counted on the shelf
        if qty < 0:
            raise StockError("A count cannot be negative.")
        delta = qty - have
        if delta == 0:
            audit.log(db, cid, user_id, "stock.count", "stock_item", item_id, "no change")
            return None
    if have + delta < 0:
        raise StockError(f"Only {have} {item['unit']} in stock. That would take it below zero.")
    if from_move_id is not None:
        batch = _batch(db, cid, item_id, from_move_id)
        if delta < 0 and batch["left"] < -delta:
            raise StockError("There is not that much left in that batch.")
        if delta > 0 and batch["start"] - batch["left"] < delta:
            raise StockError("That is more than was taken out of that batch.")
    cur = db.execute(
        """INSERT INTO stock_moves(clinic_id, item_id, qty, kind, unit_cost_p, expires_on, note, moved_on, created_by, batch_no, from_move_id)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""", (cid, item_id, delta, kind, cost, expiry, note, day, user_id, batch_no, from_move_id))
    audit.log(db, cid, user_id, f"stock.{kind}", "stock_item", item_id, str(delta))
    return cur.lastrowid


def history(db, cid, item_id, limit=100):
    return db.execute("""SELECT m.*, u.display_name FROM stock_moves m LEFT JOIN users u ON u.id = m.created_by
                         WHERE m.clinic_id=? AND m.item_id=? ORDER BY m.id DESC LIMIT ?""", (cid, item_id, limit)).fetchall()


MOVE_COLS = "id, qty, unit_cost_p, expires_on, batch_no, from_move_id, recalled_on"


def _all_batches(moves):
    """Every delivery with what is left of it. A move taken from one batch counts against that batch; every other move going out is taken
    from the batch that expires first. `moves` are rows in id order."""
    batches = {m["id"]: {"qty": m["qty"], "start": m["qty"], "expires_on": m["expires_on"], "cost_p": m["unit_cost_p"], "id": m["id"],
                         "batch_no": m["batch_no"], "recalled_on": m["recalled_on"]}
               for m in moves if m["qty"] > 0 and not m["from_move_id"]}
    used = 0
    for m in moves:
        if m["from_move_id"] and m["from_move_id"] in batches:
            batches[m["from_move_id"]]["qty"] += m["qty"]
        elif m["qty"] < 0:
            used -= m["qty"]
    order = sorted(batches.values(), key=lambda b: (b["expires_on"] is None, b["expires_on"] or "", b["id"]))
    for b in order:
        take = min(b["qty"], used)
        b["qty"] -= take
        used -= take
    return order


def _batches(moves):
    """What is left of each delivery, soonest expiry first."""
    return [b for b in _all_batches(moves) if b["qty"] > 0]


def _rows(db, cid, item_id):
    return db.execute(f"SELECT {MOVE_COLS} FROM stock_moves WHERE clinic_id=? AND item_id=? ORDER BY id", (cid, item_id)).fetchall()


def batches(db, cid, item_id):
    return _batches(_rows(db, cid, item_id))


def _batch_no(value):
    """A supplier's batch (lot) number: letters, digits, dashes, dots and slashes, up to 40 characters, kept in capitals."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise StockError("A batch number has letters, digits, dashes, dots or slashes, up to 40 characters.")
    value = value.strip().upper()
    if not value:
        return None
    if len(value) > 40 or not all(c.isascii() and (c.isalnum() or c in "-./ ") for c in value):
        raise StockError("A batch number has letters, digits, dashes, dots or slashes, up to 40 characters.")
    return value


def _batch(db, cid, item_id, move_id):
    """One delivery of this item, with what is left of it, or a refusal."""
    if isinstance(move_id, int) and not isinstance(move_id, bool):
        for b in _all_batches(_rows(db, cid, item_id)):
            if b["id"] == move_id:
                b["left"] = b["qty"]
                return b
    raise StockError("Pick a batch of this item.")


def usable(db, clinic, item_id):
    """Batches that can be handed over: something left, in date (or no date), not recalled. Soonest expiry first."""
    today = _today(clinic).isoformat()
    return [b for b in batches(db, clinic["id"], item_id) if not b["recalled_on"] and not (b["expires_on"] and b["expires_on"] < today)]


def take(db, clinic, user_id, item_id, qty, note=None):
    """Take `qty` out for use from batches in date and not recalled, soonest expiry first. Returns [(move id, batch, how many)].
    Expired or recalled stock is never taken."""
    if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
        raise StockError("Enter how many were used.")
    _begin(db)
    if not get_item(db, clinic["id"], item_id):
        raise LookupError("item")
    item = get_item(db, clinic["id"], item_id)
    good = usable(db, clinic, item_id)
    if sum(b["qty"] for b in good) < qty:
        have = level(db, clinic["id"], item_id)
        if have >= qty:
            raise StockError("There is not enough stock in date. Expired or recalled stock cannot be handed over.")
        raise StockError(f"Only {have} {item['unit']} in stock. That would take it below zero.")
    out, left = [], qty
    for b in good:
        n = min(b["qty"], left)
        if n:
            out.append((move(db, clinic, user_id, item_id, "use", n, note=note, from_move_id=b["id"]), b, n))
            left -= n
        if not left:
            break
    return out


def write_off(db, clinic, user_id, item_id, batch_id):
    """Waste what is left of one batch (for example when it has expired). Returns the move id."""
    b = _batch(db, clinic["id"], item_id, batch_id)
    if b["left"] <= 0:
        raise StockError("Nothing is left in that batch.")
    return move(db, clinic, user_id, item_id, "waste", b["left"], note="Batch written off", from_move_id=b["id"])


def recall(db, clinic, user, item_id, batch_id):
    """A manager marks a batch as recalled: it is never handed over again. What is left stays counted until it is written off."""
    cid = clinic["id"]
    if user["role"] != "manager":
        raise StockError("Only a manager can recall a batch.")
    b = _batch(db, cid, item_id, batch_id)
    if b["recalled_on"]:
        raise StockError("That batch is already recalled.")
    db.execute("UPDATE stock_moves SET recalled_on = ?, recalled_by = ? WHERE id = ? AND clinic_id = ? AND item_id = ?",
               (_today(clinic).isoformat(), user["id"], b["id"], cid, item_id))
    audit.log(db, cid, user["id"], "stock.recall", "stock_item", item_id, f"batch {b['id']}")


def batch_info(db, clinic, item_id, batch_id):
    return _batch(db, clinic["id"], item_id, batch_id)


def received_by(db, cid, batch_id):
    """Who was handed medicine from one batch: each dispense, with the person, the day, how many and whether it was taken back."""
    return db.execute(
        """SELECT b.qty, b.dispense_id, d.status, d.dispensed_at, d.patient_id, p.first_name, p.last_name, i.name, i.strength
           FROM dispense_batches b JOIN dispenses d ON d.id = b.dispense_id AND d.clinic_id = b.clinic_id
           JOIN patients p ON p.id = d.patient_id AND p.clinic_id = d.clinic_id JOIN prescription_items i ON i.id = d.prescription_item_id
           WHERE b.clinic_id = ? AND b.batch_move_id = ? ORDER BY d.dispensed_at, d.id""", (cid, batch_id)).fetchall()


def supplied_from(db, cid, batch_id):
    """0.124: who was given a vaccine dose or a family planning supply from one batch, with the day, how many and whether it was struck out."""
    rows = [dict(r, kind="immunisation") for r in db.execute(
        """SELECT -m.qty AS qty, i.patient_id, i.given_on AS day, i.void_reason, p.first_name, p.last_name, v.vaccine AS what
           FROM immunisations i JOIN stock_moves m ON m.id = i.stock_move_id AND m.clinic_id = i.clinic_id
           JOIN patients p ON p.id = i.patient_id AND p.clinic_id = i.clinic_id JOIN vaccine_doses v ON v.id = i.dose_id AND v.clinic_id = i.clinic_id
           WHERE i.clinic_id = ? AND m.from_move_id = ?""", (cid, batch_id)).fetchall()]
    rows += [dict(r, kind="family_planning") for r in db.execute(
        """SELECT -m.qty AS qty, f.patient_id, f.seen_on AS day, f.void_reason, p.first_name, p.last_name, f.method AS what
           FROM fp_visit_moves x JOIN stock_moves m ON m.id = x.move_id AND m.clinic_id = x.clinic_id
           JOIN fp_visits f ON f.id = x.visit_id AND f.clinic_id = x.clinic_id JOIN patients p ON p.id = f.patient_id AND p.clinic_id = f.clinic_id
           WHERE x.clinic_id = ? AND m.from_move_id = ?""", (cid, batch_id)).fetchall()]
    rows += [dict(r, kind="malaria") for r in db.execute(          # 0.139
        """SELECT -m.qty AS qty, c.patient_id, c.seen_on AS day, c.void_reason, p.first_name, p.last_name, x.kind AS what
           FROM malaria_case_moves x JOIN stock_moves m ON m.id = x.move_id AND m.clinic_id = x.clinic_id
           JOIN malaria_cases c ON c.id = x.case_id AND c.clinic_id = x.clinic_id JOIN patients p ON p.id = c.patient_id AND p.clinic_id = c.clinic_id
           WHERE x.clinic_id = ? AND m.from_move_id = ?""", (cid, batch_id)).fetchall()]
    rows += [dict(r, kind="iptp") for r in db.execute(
        """SELECT -m.qty AS qty, d.patient_id, d.given_on AS day, d.void_reason, p.first_name, p.last_name, 'sp' AS what
           FROM iptp_dose_moves x JOIN stock_moves m ON m.id = x.move_id AND m.clinic_id = x.clinic_id
           JOIN iptp_doses d ON d.id = x.dose_id AND d.clinic_id = x.clinic_id JOIN patients p ON p.id = d.patient_id AND p.clinic_id = d.clinic_id
           WHERE x.clinic_id = ? AND m.from_move_id = ?""", (cid, batch_id)).fetchall()]
    return sorted(rows, key=lambda r: (r["day"], r["patient_id"]))


def items(db, clinic, q=None, include_off=False, category=None):
    cid, today = clinic["id"], _today(clinic).isoformat()
    soon = (parse_date(today) + timedelta(days=60)).isoformat()
    moves = {}
    for m in db.execute(f"SELECT item_id, {MOVE_COLS} FROM stock_moves WHERE clinic_id=? ORDER BY id", (cid,)):
        moves.setdefault(m["item_id"], []).append(m)
    sql = """SELECT i.*, s.name AS supplier_name FROM stock_items i LEFT JOIN suppliers s ON s.id = i.supplier_id WHERE i.clinic_id = ?"""
    args = [cid]
    if not include_off:
        sql += " AND i.active = 1"
    if q:
        sql += " AND (i.name LIKE ? OR i.sku LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    if category:
        sql += " AND i.category = ?"
        args.append(category)
    out = []
    for r in db.execute(sql + " ORDER BY i.category, i.name", args).fetchall():
        bs = _batches(moves.get(r["id"], []))
        have = sum(b["qty"] for b in bs)
        expired = sum(b["qty"] for b in bs if b["expires_on"] and b["expires_on"] < today)
        expiring = sum(b["qty"] for b in bs if b["expires_on"] and today <= b["expires_on"] <= soon)
        nxt = next((b["expires_on"] for b in bs if b["expires_on"]), None)
        out.append({"item": r, "level": have, "value_p": sum(b["qty"] * b["cost_p"] for b in bs), "expired": expired,
                    "expiring": expiring, "next_expiry": nxt,
                    "low": bool(r["active"] and r["reorder_level"] and have <= r["reorder_level"])})
    return out


def to_order(db, clinic):
    """Items at or below their reorder level, grouped by supplier, with a suggested quantity."""
    groups = {}
    for row in items(db, clinic):
        if not row["low"]:
            continue
        it = row["item"]
        want = it["reorder_qty"] or max(it["reorder_level"] * 2 - row["level"], 1)
        key = it["supplier_id"] or 0
        g = groups.setdefault(key, {"supplier": it["supplier_name"] or "No supplier set", "supplier_id": it["supplier_id"], "lines": [], "total_p": 0})
        g["lines"].append({"item": it, "level": row["level"], "want": want, "cost_p": want * it["cost_p"]})
        g["total_p"] += want * it["cost_p"]
    return sorted(groups.values(), key=lambda g: (g["supplier_id"] is None, g["supplier"]))


def expiring(db, clinic, days=60):
    """Batches that have expired or will within `days`, with how many are left."""
    cid, today = clinic["id"], _today(clinic)
    cutoff = (today + timedelta(days=days)).isoformat()
    out = []
    for row in items(db, clinic):
        for b in batches(db, cid, row["item"]["id"]):
            if b["expires_on"] and b["expires_on"] <= cutoff:
                out.append({"item": row["item"], "qty": b["qty"], "expires_on": b["expires_on"], "expired": b["expires_on"] < today.isoformat()})
    return sorted(out, key=lambda r: r["expires_on"])


def summary(db, clinic):
    rows = items(db, clinic)
    return {"items": len(rows), "value_p": sum(r["value_p"] for r in rows), "low": sum(1 for r in rows if r["low"]),
            "expired": sum(1 for r in rows if r["expired"]), "expiring": sum(1 for r in rows if r["expiring"])}
