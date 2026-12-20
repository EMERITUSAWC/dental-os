"""Controlled drugs register (version 0.86).

The register is the stock ledger for every stock item linked to a controlled drug, shown in order with a running balance, who did it,
who witnessed it and (for a dispense) which patient. Around it:
- A check is a physical count by one person with a second person as witness. A count that does not match the ledger is a discrepancy
  and needs a note; a manager must then deal with it (and may post the correction). Nothing is changed silently.
- A destruction takes stock out with a reason and a witness.
- Any waste, correction or count made some other way (through the ordinary Stock screens) still shows in the register, marked "Not witnessed".
Checks, destructions and resolutions are never edited or deleted.
"""
from . import audit, permissions, stock as ST
from .timeutil import now_local, parse_date

CHECK_EVERY_DAYS = 7
NEEDS_WITNESS = ("waste", "adjust", "count")


class CdError(Exception):
    pass


def _stamp(clinic):
    return now_local(clinic["timezone"]).strftime("%Y-%m-%d %H:%M")


def _today(clinic):
    return now_local(clinic["timezone"]).date()


def _text(value, limit):
    return (value or "").strip()[:limit]


def _clinical(user):
    if not permissions.can_clinical(user):
        raise CdError("Only a dentist, assistant or manager can do this.")


def _witness(db, clinic, user, witness_id):
    if not witness_id:
        raise CdError("A second member of staff must witness this. Pick who witnessed it.")
    if witness_id == user["id"]:
        raise CdError("The witness must be someone other than the person doing it.")
    w = db.execute("SELECT * FROM users WHERE id = ? AND clinic_id = ? AND active = 1", (witness_id, clinic["id"])).fetchone()
    if not w or not permissions.can_clinical(w):
        raise CdError("The witness must be an active dentist, assistant or manager of this clinic.")
    return w["id"]


def is_controlled(db, cid, item_id):
    return bool(db.execute("""SELECT 1 FROM pharm_links l JOIN drugs d ON d.id = l.drug_id AND d.clinic_id = l.clinic_id
                              WHERE l.clinic_id = ? AND l.stock_item_id = ? AND d.controlled = 1""", (cid, item_id)).fetchone())


def _item(db, cid, item_id):
    item = ST.get_item(db, cid, item_id) if item_id else None
    if not item or not is_controlled(db, cid, item_id):
        raise CdError("That is not a controlled drug in this clinic.")
    return item


def items(db, clinic, today=None):
    """Controlled stock items with their balance, last check, whether a check is due and open discrepancies."""
    cid = clinic["id"]
    today = today or _today(clinic)
    ids = [r[0] for r in db.execute("""SELECT DISTINCT l.stock_item_id FROM pharm_links l JOIN drugs d ON d.id = l.drug_id AND d.clinic_id = l.clinic_id
                                       WHERE l.clinic_id = ? AND d.controlled = 1""", (cid,))]
    out = []
    for i in ids:
        item = ST.get_item(db, cid, i)
        if not item:
            continue
        last = db.execute("SELECT * FROM cd_checks WHERE clinic_id = ? AND item_id = ? ORDER BY id DESC LIMIT 1", (cid, i)).fetchone()
        days = None
        if last:
            days = (today - parse_date(last["checked_at"][:10])).days
        out.append({"item": item, "balance": ST.level(db, cid, i), "last_check": last, "days_since": days,
                    "due": last is None or days >= CHECK_EVERY_DAYS,
                    "open_discrepancies": len(discrepancies(db, cid, i)),
                    "unwitnessed": sum(1 for e in register(db, cid, i) if e["flag"])})
    return sorted(out, key=lambda r: r["item"]["name"].lower())


def register(db, cid, item_id):
    """Every ledger entry for the item, oldest first, with the balance after it, who, witness, patient and a flag when a witness is missing."""
    moves = db.execute("""SELECT m.*, u.display_name AS by_name FROM stock_moves m LEFT JOIN users u ON u.id = m.created_by
                          WHERE m.clinic_id = ? AND m.item_id = ? ORDER BY m.id""", (cid, item_id)).fetchall()
    names = {r["id"]: r["display_name"] for r in db.execute("SELECT id, display_name FROM users WHERE clinic_id = ?", (cid,))}
    disp = {r["move_id"]: r for r in db.execute("SELECT * FROM pharm_dispenses WHERE clinic_id = ? AND stock_item_id = ?", (cid, item_id))}
    returns = {r["return_move_id"]: r for r in db.execute(
        "SELECT * FROM pharm_dispenses WHERE clinic_id = ? AND stock_item_id = ? AND return_move_id IS NOT NULL", (cid, item_id))}
    dest = {r["move_id"]: r for r in db.execute("SELECT * FROM cd_destructions WHERE clinic_id = ? AND item_id = ?", (cid, item_id))}
    fixes = {r["move_id"]: r for r in db.execute("SELECT * FROM cd_resolutions WHERE clinic_id = ? AND move_id IS NOT NULL", (cid,))}
    patients = {r["id"]: f"{r['first_name']} {r['last_name']}" for r in db.execute(
        """SELECT DISTINCT p.id, p.first_name, p.last_name FROM patients p JOIN pharm_dispenses d ON d.patient_id = p.id AND d.clinic_id = p.clinic_id
           WHERE d.clinic_id = ? AND d.stock_item_id = ?""", (cid, item_id))}
    bal, out = 0, []
    for m in moves:
        bal += m["qty"]
        e = {"id": m["id"], "date": m["moved_on"], "kind": m["kind"], "label": ST.KINDS.get(m["kind"], m["kind"]), "qty": m["qty"], "balance": bal, "by": m["by_name"] or "", "witness": "",
             "patient": "", "note": m["note"] or "", "flag": False}
        d = disp.get(m["id"])
        if d:
            e["witness"] = names.get(d["witness_id"], "")
            e["patient"] = patients.get(d["patient_id"], "")
            e["flag"] = not d["witness_id"]
        elif m["id"] in returns:
            e["patient"] = patients.get(returns[m["id"]]["patient_id"], "")
            e["flag"] = True
        elif m["id"] in dest:
            e["witness"] = names.get(dest[m["id"]]["witness_id"], "")
            e["note"] = dest[m["id"]]["reason"]
        elif m["id"] in fixes:
            e["note"] = fixes[m["id"]]["note"]
        elif m["kind"] in NEEDS_WITNESS:
            e["flag"] = True
        out.append(e)
    return out


# ----------------------------------------------------------------------------------------------------------------- checks
def check(db, clinic, user, item_id, counted, witness_id, note=None):
    cid = clinic["id"]
    _clinical(user)
    _item(db, cid, item_id)
    if not isinstance(counted, int) or isinstance(counted, bool) or counted < 0:
        raise CdError("Enter what you counted, as a whole number.")
    wid = _witness(db, clinic, user, witness_id)
    expected = ST.level(db, cid, item_id)
    note = _text(note, 300) or None
    diff = counted != expected
    if diff and not note:
        raise CdError("The count does not match the register. Write what you think happened.")
    chk = db.execute("""INSERT INTO cd_checks(clinic_id, item_id, expected, counted, discrepancy, note, checked_by, witness_id, checked_at)
                        VALUES (?,?,?,?,?,?,?,?,?)""", (cid, item_id, expected, counted, 1 if diff else 0, note, user["id"], wid, _stamp(clinic))).lastrowid
    audit.log(db, cid, user["id"], "cd.check", "stock_item", item_id, f"expected {expected}, counted {counted}")
    return chk


def discrepancies(db, cid, item_id=None):
    """Checks that did not match and have not yet been dealt with."""
    sql = """SELECT c.* FROM cd_checks c WHERE c.clinic_id = ? AND c.discrepancy = 1
             AND NOT EXISTS (SELECT 1 FROM cd_resolutions r WHERE r.check_id = c.id AND r.clinic_id = c.clinic_id)"""
    args = [cid]
    if item_id:
        sql += " AND c.item_id = ?"
        args.append(item_id)
    return db.execute(sql + " ORDER BY c.id", args).fetchall()


def resolve(db, clinic, user, check_id, note, adjust=False):
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise CdError("Only a manager can close a discrepancy.")
    chk = db.execute("SELECT * FROM cd_checks WHERE id = ? AND clinic_id = ?", (check_id, cid)).fetchone()
    if not chk or not chk["discrepancy"]:
        raise CdError("That discrepancy was not found.")
    if db.execute("SELECT 1 FROM cd_resolutions WHERE check_id = ? AND clinic_id = ?", (check_id, cid)).fetchone():
        raise CdError("That discrepancy has already been dealt with.")
    note = _text(note, 300)
    if not note:
        raise CdError("Write how this was dealt with, for the record.")
    move_id = None
    if adjust:
        delta = chk["counted"] - chk["expected"]
        try:
            move_id = ST.move(db, clinic, user["id"], chk["item_id"], "adjust", delta, note=f"Controlled drug discrepancy: {note}"[:200])
        except ST.StockError as exc:
            raise CdError(str(exc))
    db.execute("INSERT INTO cd_resolutions(clinic_id, check_id, note, move_id, resolved_by, resolved_at) VALUES (?,?,?,?,?,?)",
               (cid, check_id, note, move_id, user["id"], _stamp(clinic)))
    audit.log(db, cid, user["id"], "cd.resolve", "cd_check", check_id, "ledger corrected" if adjust else "no correction")


def destroy(db, clinic, user, item_id, qty, reason, witness_id):
    cid = clinic["id"]
    _clinical(user)
    _item(db, cid, item_id)
    if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
        raise CdError("Enter how many were destroyed, as a whole number.")
    reason = _text(reason, 200)
    if not reason:
        raise CdError("Say why it is being destroyed, for example expired or broken.")
    wid = _witness(db, clinic, user, witness_id)
    try:
        move_id = ST.move(db, clinic, user["id"], item_id, "waste", qty, note=f"Destroyed: {reason}"[:200])
    except ST.StockError as exc:
        raise CdError(str(exc))
    did = db.execute("""INSERT INTO cd_destructions(clinic_id, item_id, qty, reason, move_id, done_by, witness_id, done_at)
                        VALUES (?,?,?,?,?,?,?,?)""", (cid, item_id, qty, reason, move_id, user["id"], wid, _stamp(clinic))).lastrowid
    audit.log(db, cid, user["id"], "cd.destroy", "stock_item", item_id, f"{qty} destroyed")
    return did


def checks(db, cid, item_id, limit=50):
    return db.execute("""SELECT c.*, u.display_name AS by_name, w.display_name AS witness_name,
                         (SELECT note FROM cd_resolutions r WHERE r.check_id = c.id) AS resolution
                         FROM cd_checks c LEFT JOIN users u ON u.id = c.checked_by LEFT JOIN users w ON w.id = c.witness_id
                         WHERE c.clinic_id = ? AND c.item_id = ? ORDER BY c.id DESC LIMIT ?""", (cid, item_id, limit)).fetchall()


def attention(db, clinic):
    rows = items(db, clinic)
    return {"cd_due": sum(1 for r in rows if r["due"]), "cd_discrepancies": sum(r["open_discrepancies"] for r in rows)}


def csv_rows(db, cid, item_id):
    """Rows for an export an inspector can read. Cells that a spreadsheet could run as a formula are made safe."""
    def safe(v):
        if isinstance(v, int):
            return v
        v = "" if v is None else str(v)
        return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v
    out = [["Date", "What happened", "Change", "Balance", "Done by", "Witness", "Patient", "Note", "Witness missing"]]
    for e in register(db, cid, item_id):
        out.append([safe(x) for x in (e["date"], ST.KINDS.get(e["kind"], e["kind"]), e["qty"], e["balance"], e["by"], e["witness"], e["patient"], e["note"],
                                      "Yes" if e["flag"] else "")])
    return out
