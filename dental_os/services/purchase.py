"""Purchase orders to suppliers (version 0.87).

A manager makes an order for one supplier (from the low-stock suggestions, or by hand), edits it while it is a draft, and sends it. Staff then
receive each line as the goods arrive: the quantity goes into stock (with its lot and expiry, which a medicine linked to pharmacy must have)
and the line shows how much is still to come. More cannot be received than was ordered. A sent order's lines are fixed; a mistake is cancelled
and re-made. Receipts are never edited or deleted. Nothing is sent to the supplier by this program: the order can be shown as plain text to
paste into a message.
"""
from . import audit, permissions, pharmrecall as RC, stock as ST
from .timeutil import now_local


class PurchaseError(Exception):
    pass


def _stamp(clinic):
    return now_local(clinic["timezone"]).strftime("%Y-%m-%d %H:%M")


def _manager(user):
    if not user or user["role"] != "manager":
        raise PurchaseError("Only a manager can do this.")


def _whole(n):
    if not isinstance(n, int) or isinstance(n, bool) or n <= 0:
        raise PurchaseError("Enter a whole number above zero.")
    return n


# --------------------------------------------------------------------------------------------------------------- reading
def get(db, cid, oid):
    return db.execute("""SELECT o.*, s.name AS supplier_name, s.phone AS supplier_phone, s.email AS supplier_email FROM purchase_orders o
                         JOIN suppliers s ON s.id = o.supplier_id AND s.clinic_id = o.clinic_id WHERE o.id = ? AND o.clinic_id = ?""", (oid, cid)).fetchone()


def lines(db, cid, oid):
    """Each line with how many have arrived and how many are still to come."""
    out = []
    for r in db.execute("""SELECT l.*, i.name AS item_name, i.unit, i.sku,
                           COALESCE((SELECT SUM(qty) FROM purchase_receipts p WHERE p.line_id = l.id AND p.clinic_id = l.clinic_id), 0) AS received
                           FROM purchase_lines l JOIN stock_items i ON i.id = l.item_id AND i.clinic_id = l.clinic_id
                           WHERE l.clinic_id = ? AND l.order_id = ? ORDER BY i.name""", (cid, oid)):
        d = dict(r)
        d["outstanding"] = r["qty"] - r["received"]
        d["total_p"] = r["qty"] * r["unit_cost_p"]
        out.append(d)
    return out


def state(order, ls):
    """draft, sent, partly, received or cancelled."""
    if order["status"] != "sent":
        return order["status"]
    got = sum(l["received"] for l in ls)
    if got and all(l["outstanding"] == 0 for l in ls):
        return "received"
    return "partly" if got else "sent"


def orders(db, cid, limit=100):
    out = []
    for o in db.execute("""SELECT o.*, s.name AS supplier_name FROM purchase_orders o JOIN suppliers s ON s.id = o.supplier_id AND s.clinic_id = o.clinic_id
                           WHERE o.clinic_id = ? ORDER BY o.id DESC LIMIT ?""", (cid, limit)).fetchall():
        ls = lines(db, cid, o["id"])
        out.append({"order": o, "state": state(o, ls), "lines": len(ls), "total_p": sum(l["total_p"] for l in ls)})
    return out


def on_order(db, cid, item_id):
    """How many of the item are still to arrive on sent orders."""
    row = db.execute("""SELECT COALESCE(SUM(l.qty), 0) - COALESCE(SUM((SELECT COALESCE(SUM(p.qty), 0) FROM purchase_receipts p WHERE p.line_id = l.id)), 0)
                        FROM purchase_lines l JOIN purchase_orders o ON o.id = l.order_id AND o.clinic_id = l.clinic_id
                        WHERE l.clinic_id = ? AND l.item_id = ? AND o.status = 'sent'""", (cid, item_id)).fetchone()
    return max(row[0] or 0, 0)


def waiting(db, cid):
    """Sent orders with something still to come."""
    return sum(1 for o in orders(db, cid) if o["state"] in ("sent", "partly"))


def suggestions(db, clinic):
    """The low-stock groups with a supplier, minus what is already on a sent order or a draft."""
    cid, out = clinic["id"], []
    for grp in ST.to_order(db, clinic):
        if not grp["supplier_id"]:
            continue
        keep = []
        for l in grp["lines"]:
            drafted = db.execute("""SELECT COALESCE(SUM(l.qty), 0) FROM purchase_lines l JOIN purchase_orders o ON o.id = l.order_id AND o.clinic_id = l.clinic_id
                                    WHERE l.clinic_id = ? AND l.item_id = ? AND o.status = 'draft'""", (cid, l["item"]["id"])).fetchone()[0]
            if l["level"] + on_order(db, cid, l["item"]["id"]) + drafted <= l["item"]["reorder_level"]:
                keep.append(l)
        if keep:
            out.append(dict(grp, lines=keep))
    return out


def as_text(db, clinic, oid):
    o = get(db, clinic["id"], oid)
    if not o:
        raise PurchaseError("That order was not found.")
    ls = lines(db, clinic["id"], oid)
    rows = [f"Order {o['id']} to {o['supplier_name']}", f"From {clinic['name']}", ""]
    rows += [f"{l['qty']} x {l['item_name']}" + (f" ({l['sku']})" if l["sku"] else "") for l in ls]
    if o["note"]:
        rows += ["", o["note"]]
    return "\n".join(rows)


# --------------------------------------------------------------------------------------------------------------- making
def _draft(db, cid, oid):
    o = get(db, cid, oid)
    if not o:
        raise PurchaseError("That order was not found.")
    if o["status"] != "draft":
        raise PurchaseError("That order has been sent, so its lines are fixed. Cancel it and make a new one.")
    return o


def create(db, clinic, user, supplier_id, note=None, from_suggestion=False):
    cid = clinic["id"]
    _manager(user)
    sup = db.execute("SELECT * FROM suppliers WHERE id = ? AND clinic_id = ? AND active = 1", (supplier_id, cid)).fetchone()
    if not sup:
        raise PurchaseError("Pick a supplier from this clinic.")
    picks = []
    if from_suggestion:
        picks = [grp for grp in suggestions(db, clinic) if grp["supplier_id"] == supplier_id]
        if not picks:
            raise PurchaseError("Nothing is waiting to be ordered from that supplier.")
    oid = db.execute("INSERT INTO purchase_orders(clinic_id, supplier_id, status, note, created_by, created_at) VALUES (?,?, 'draft', ?, ?, ?)",
                     (cid, supplier_id, (note or "").strip()[:300] or None, user["id"], _stamp(clinic))).lastrowid
    for grp in picks:
        for l in grp["lines"]:
            db.execute("INSERT INTO purchase_lines(clinic_id, order_id, item_id, qty, unit_cost_p) VALUES (?,?,?,?,?)",
                       (cid, oid, l["item"]["id"], l["want"], l["item"]["cost_p"]))
    audit.log(db, cid, user["id"], "purchase.create", "purchase_order", oid, sup["name"])
    return oid


def add_line(db, clinic, user, oid, item_id, qty):
    cid = clinic["id"]
    _manager(user)
    o = _draft(db, cid, oid)
    qty = _whole(qty)
    item = ST.get_item(db, cid, item_id) if item_id else None
    if not item or not item["active"]:
        raise PurchaseError("Pick a stock item from this clinic.")
    if item["supplier_id"] != o["supplier_id"]:
        raise PurchaseError("That item is bought from a different supplier. Change its supplier under Stock first.")
    if db.execute("SELECT 1 FROM purchase_lines WHERE order_id = ? AND item_id = ? AND clinic_id = ?", (oid, item_id, cid)).fetchone():
        raise PurchaseError("That item is already on this order. Change its quantity instead.")
    lid = db.execute("INSERT INTO purchase_lines(clinic_id, order_id, item_id, qty, unit_cost_p) VALUES (?,?,?,?,?)",
                     (cid, oid, item_id, qty, item["cost_p"])).lastrowid
    audit.log(db, cid, user["id"], "purchase.line", "purchase_order", oid, f"{qty} x {item['name']}")
    return lid


def _line(db, cid, oid, lid):
    l = db.execute("SELECT * FROM purchase_lines WHERE id = ? AND order_id = ? AND clinic_id = ?", (lid, oid, cid)).fetchone()
    if not l:
        raise PurchaseError("That line was not found.")
    return l


def set_qty(db, clinic, user, oid, lid, qty):
    cid = clinic["id"]
    _manager(user)
    _draft(db, cid, oid)
    _line(db, cid, oid, lid)
    db.execute("UPDATE purchase_lines SET qty = ? WHERE id = ? AND clinic_id = ?", (_whole(qty), lid, cid))
    audit.log(db, cid, user["id"], "purchase.qty", "purchase_order", oid, str(qty))


def remove_line(db, clinic, user, oid, lid):
    cid = clinic["id"]
    _manager(user)
    _draft(db, cid, oid)
    _line(db, cid, oid, lid)
    db.execute("DELETE FROM purchase_lines WHERE id = ? AND clinic_id = ?", (lid, cid))
    audit.log(db, cid, user["id"], "purchase.remove", "purchase_order", oid, f"line {lid}")


def send(db, clinic, user, oid):
    cid = clinic["id"]
    _manager(user)
    _draft(db, cid, oid)
    if not lines(db, cid, oid):
        raise PurchaseError("Add at least one line before sending.")
    db.execute("UPDATE purchase_orders SET status = 'sent', sent_by = ?, sent_at = ? WHERE id = ? AND clinic_id = ?", (user["id"], _stamp(clinic), oid, cid))
    audit.log(db, cid, user["id"], "purchase.send", "purchase_order", oid)


def cancel(db, clinic, user, oid):
    cid = clinic["id"]
    _manager(user)
    o = get(db, cid, oid)
    if not o:
        raise PurchaseError("That order was not found.")
    if o["status"] == "cancelled":
        raise PurchaseError("That order is already cancelled.")
    if db.execute("""SELECT 1 FROM purchase_receipts p JOIN purchase_lines l ON l.id = p.line_id WHERE l.order_id = ? AND l.clinic_id = ?""", (oid, cid)).fetchone():
        raise PurchaseError("Some of this order has already arrived, so it cannot be cancelled.")
    db.execute("UPDATE purchase_orders SET status = 'cancelled', cancelled_by = ?, cancelled_at = ? WHERE id = ? AND clinic_id = ?",
               (user["id"], _stamp(clinic), oid, cid))
    audit.log(db, cid, user["id"], "purchase.cancel", "purchase_order", oid)


# ------------------------------------------------------------------------------------------------------------- receiving
def receive(db, clinic, user, oid, lid, qty, lot=None, expires_on=None):
    cid = clinic["id"]
    if not permissions.can_clinical(user):
        raise PurchaseError("Only a dentist, assistant or manager can receive stock.")
    o = get(db, cid, oid)
    if not o:
        raise PurchaseError("That order was not found.")
    if o["status"] != "sent":
        raise PurchaseError("Only a sent order can be received against.")
    l = _line(db, cid, oid, lid)
    qty = _whole(qty)
    got = db.execute("SELECT COALESCE(SUM(qty), 0) FROM purchase_receipts WHERE line_id = ? AND clinic_id = ?", (lid, cid)).fetchone()[0]
    if qty > l["qty"] - got:
        raise PurchaseError("That is more than is still to come on this line.")
    lot = (lot or "").strip()[:60]
    linked = db.execute("SELECT 1 FROM pharm_links WHERE clinic_id = ? AND stock_item_id = ?", (cid, l["item_id"])).fetchone()
    if linked and not lot:
        raise PurchaseError("Write the lot number from the box. A medicine must be received with its lot.")
    expires_on = (expires_on or "").strip() or None
    note = f"Order {oid} from {o['supplier_name']}"[:200]
    try:
        if lot:
            move_id = RC.receive(db, clinic, user["id"], l["item_id"], qty, lot, unit_cost_p=l["unit_cost_p"], expires_on=expires_on, note=note)
        else:
            move_id = ST.move(db, clinic, user["id"], l["item_id"], "receive", qty, unit_cost_p=l["unit_cost_p"], expires_on=expires_on, note=note)
    except (RC.RecallError, ST.StockError) as exc:
        raise PurchaseError(str(exc))
    rid = db.execute("""INSERT INTO purchase_receipts(clinic_id, line_id, qty, lot, expires_on, move_id, received_by, received_at)
                        VALUES (?,?,?,?,?,?,?,?)""", (cid, lid, qty, lot or None, expires_on, move_id, user["id"], _stamp(clinic))).lastrowid
    audit.log(db, cid, user["id"], "purchase.receive", "purchase_order", oid, f"{qty} of line {lid}")
    return rid
