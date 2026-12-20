"""Pharmacy stock counts (version 0.90).

Someone counts what is on the shelf for each medicine and writes the number down. Each line keeps the number the stock record
showed at that moment next to the number counted, so the difference is a fact about that moment and later dispensing does not
change it. Nothing in the stock record moves while the count is open. A manager then applies the count, and every difference becomes
one correction in the stock record with a note that names the count. The manager cannot apply a difference that they counted themselves.

What a count does NOT do: controlled drugs are left out (their own register has witnessed checks), and a shortage is taken from
the delivery that expires first, the way the stock record always works, so if the missing tablets were really from another lot the
lot figures will be off until that lot is corrected on its own. Applied and cancelled counts are never changed.
"""
from . import audit, cdregister as CD, stock as ST
from .timeutil import now_local


class CountError(Exception):
    pass


def _stamp(clinic):
    return now_local(clinic["timezone"]).strftime("%Y-%m-%d %H:%M")


def _manager(user):
    if not user or user["role"] != "manager":
        raise CountError("Only a manager can do this.")


def get(db, cid, count_id):
    return db.execute("SELECT * FROM pharm_counts WHERE id = ? AND clinic_id = ?", (count_id, cid)).fetchone()


def counts(db, cid, limit=50):
    out = []
    for c in db.execute("SELECT * FROM pharm_counts WHERE clinic_id = ? ORDER BY id DESC LIMIT ?", (cid, limit)).fetchall():
        ls = lines(db, cid, c["id"])
        out.append({"count": c, "lines": len(ls), "counted": sum(1 for l in ls if l["counted"] is not None),
                    "differences": sum(1 for l in ls if l["variance"]), })
    return out


def open_count(db, cid):
    return db.execute("SELECT * FROM pharm_counts WHERE clinic_id = ? AND status = 'open'", (cid,)).fetchone()


def lines(db, cid, count_id):
    out = []
    for r in db.execute("""SELECT l.*, i.name AS item_name, i.unit, u.display_name AS counter FROM pharm_count_lines l
                           JOIN stock_items i ON i.id = l.item_id AND i.clinic_id = l.clinic_id
                           LEFT JOIN users u ON u.id = l.counted_by
                           WHERE l.clinic_id = ? AND l.count_id = ? ORDER BY i.name""", (cid, count_id)):
        d = dict(r)
        d["variance"] = None if r["counted"] is None else r["counted"] - r["expected"]
        out.append(d)
    return out


def _shelf_items(db, clinic):
    """Active stock items linked to a medicine, except controlled drugs."""
    cid = clinic["id"]
    skip = {row["item"]["id"] for row in CD.items(db, clinic)}
    linked = {r[0] for r in db.execute("SELECT stock_item_id FROM pharm_links WHERE clinic_id = ?", (cid,))}
    return [r["item"] for r in ST.items(db, clinic) if r["item"]["id"] in linked and r["item"]["id"] not in skip]


def start(db, clinic, user, note=None):
    cid = clinic["id"]
    if open_count(db, cid):
        raise CountError("A count is already open. Finish or cancel it first.")
    note = (note or "").strip()[:200] or None
    items = _shelf_items(db, clinic)
    if not items:
        raise CountError("No medicines are linked to stock yet, so there is nothing to count.")
    cur = db.execute("INSERT INTO pharm_counts(clinic_id, note, started_by, started_at) VALUES (?,?,?,?)", (cid, note, user["id"], _stamp(clinic)))
    for it in items:
        db.execute("INSERT INTO pharm_count_lines(clinic_id, count_id, item_id) VALUES (?,?,?)", (cid, cur.lastrowid, it["id"]))
    audit.log(db, cid, user["id"], "pharm.count_start", "pharm_count", cur.lastrowid, f"{len(items)} items")
    return cur.lastrowid


def _open(db, cid, count_id):
    c = get(db, cid, count_id)
    if not c:
        raise LookupError("count")
    if c["status"] != "open":
        raise CountError("This count is closed.")
    return c


def record(db, clinic, user, count_id, item_id, counted, note=None):
    """Write down what was counted for one medicine. Counting again replaces the earlier number while the count is open."""
    cid = clinic["id"]
    _open(db, cid, count_id)
    if not isinstance(counted, int) or isinstance(counted, bool) or counted < 0:
        raise CountError("Enter the number counted: a whole number, zero or more.")
    line = db.execute("SELECT * FROM pharm_count_lines WHERE count_id = ? AND item_id = ? AND clinic_id = ?", (count_id, item_id, cid)).fetchone()
    if not line:
        raise CountError("That medicine is not on this count.")
    note = (note or "").strip()[:200] or None
    have = ST.level(db, cid, item_id)
    db.execute("""UPDATE pharm_count_lines SET expected = ?, counted = ?, counted_by = ?, counted_at = ?, note = ? WHERE id = ?""",
               (have, counted, user["id"], _stamp(clinic), note, line["id"]))
    audit.log(db, cid, user["id"], "pharm.count_line", "stock_item", item_id, f"{counted} vs {have}")


def apply(db, clinic, user, count_id):
    """A manager turns every difference into one correction. All or nothing."""
    cid = clinic["id"]
    _manager(user)
    c = _open(db, cid, count_id)
    ls = lines(db, cid, count_id)
    done = [l for l in ls if l["counted"] is not None]
    if not done:
        raise CountError("Nothing has been counted yet.")
    own = [l["item_name"] for l in done if l["variance"] and l["counted_by"] == user["id"]]
    if own:
        raise CountError("You counted these yourself, so someone else must apply the count: " + ", ".join(own) + ".")
    n = 0
    for l in done:
        if l["variance"]:
            try:
                ST.move(db, clinic, user["id"], l["item_id"], "adjust", l["variance"], note=f"Stock count {count_id}" + (f": {l['note']}" if l["note"] else ""))
            except ST.StockError as exc:
                raise CountError(f"{l['item_name']}: {exc}") from None
            n += 1
    db.execute("UPDATE pharm_counts SET status = 'applied', closed_by = ?, closed_at = ? WHERE id = ?", (user["id"], _stamp(clinic), count_id))
    audit.log(db, cid, user["id"], "pharm.count_apply", "pharm_count", count_id, f"{n} corrections")
    return n


def cancel(db, clinic, user, count_id):
    cid = clinic["id"]
    _manager(user)
    _open(db, cid, count_id)
    db.execute("UPDATE pharm_counts SET status = 'cancelled', closed_by = ?, closed_at = ? WHERE id = ?", (user["id"], _stamp(clinic), count_id))
    audit.log(db, cid, user["id"], "pharm.count_cancel", "pharm_count", count_id, "")
