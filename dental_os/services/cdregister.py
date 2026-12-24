"""Controlled drugs register (0.229).

A manager puts a stock item on the register. From then on every stock move of that item (in, used, wasted, corrected or counted, from any
screen) is a line of the register, with the running balance, who made it and when. Each line is witnessed by a second member of the clinical
staff, signed in as themselves: the person who made the move cannot witness it, and a line is witnessed once. Lines from before the
item was put on the register are shown, with their balance, but need no witness. A stock check counts what is
on the shelf against the book balance; it is confirmed by a second member of the clinical staff, again signed in as themselves, and a
difference is shown until a manager corrects the stock. A clinic can set how often each item should be checked (1 to 31 days, or not set).

Sources, read on 21 December 2026: NICE NG46 "Controlled drugs: safe use and management", recommendations 1.1.12 (stock checks of all
controlled drugs entered into the register, checking the balance in the register against current stock, with the date and signature of the
person checking; at least once a week for most organisations, but more or less often depending on circumstances; two people present if
possible), 1.7.4 (the witness to administration is recorded) and 1.8.4 (the person witnessing destruction signs). The Misuse of Drugs
Regulations 2001, Schedule 6. No interval is built in: each clinic sets its own.

The register holds no typed words of its own. The activity log says what happened (cd.add, cd.witness, cd.check, cd.confirm, cd.interval)
and, for a check, only whether it matched."""
from datetime import timedelta

from . import audit, permissions
from .stock import _begin, level
from .timeutil import now_local, parse_dt, to_str

MAX_COUNT, MAX_INTERVAL = 999999, 31
SOURCES = {"dispense": "Dispensed", "owing": "Owed rest handed over", "theatre": "Used in theatre"}


class CDError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _clinical(user, what="Only clinical staff can use the controlled drugs register."):
    if not permissions.can_clinical(user):
        raise CDError(what)


def _item(db, cid, item_id):
    row = db.execute("""SELECT s.*, c.id AS cd_id FROM cd_items c JOIN stock_items s ON s.id = c.item_id
                        WHERE c.clinic_id = ? AND c.item_id = ?""", (cid, item_id)).fetchone() if _id(item_id) else None
    if not row:
        raise CDError("That item is not on the controlled drugs register.")
    return row


# ------------------------------------------------------------------------------------------------------------------------- the items
def add_item(db, clinic, user, item_id, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    if not user or user["role"] != "manager":
        raise CDError("Only a manager can put an item on the controlled drugs register.")
    item = db.execute("SELECT * FROM stock_items WHERE id = ? AND clinic_id = ?", (item_id, cid)).fetchone() if _id(item_id) else None
    if not item:
        raise CDError("That stock item was not found.")
    if not item["active"]:
        raise CDError("That item is switched off. Switch it on first.")
    if db.execute("SELECT 1 FROM cd_items WHERE clinic_id = ? AND item_id = ?", (cid, item_id)).fetchone():
        raise CDError("That item is already on the register.")
    _begin(db)
    last = db.execute("SELECT COALESCE(MAX(id), 0) FROM stock_moves WHERE clinic_id = ? AND item_id = ?", (cid, item_id)).fetchone()[0]
    db.execute("INSERT INTO cd_items(clinic_id, item_id, added_by, added_at, before_move_id) VALUES (?,?,?,?,?)",
               (cid, item_id, user["id"], to_str(now), last))
    audit.log(db, cid, user["id"], "cd.add", "stock_item", item_id, "")


def items(db, clinic, now=None):
    """The register's items, with the balance, the lines waiting for a witness, the last confirmed check and whether one is due."""
    cid, now = clinic["id"], _now(clinic, now)
    every = interval(db, cid)
    out = []
    for r in db.execute("""SELECT s.id, s.name, s.unit, s.active, c.added_at FROM cd_items c JOIN stock_items s ON s.id = c.item_id
                           WHERE c.clinic_id = ? ORDER BY s.name, s.id""", (cid,)):
        last = last_check(db, cid, r["id"])
        due = bool(every) and (last is None or parse_dt(last["confirmed_at"]) + timedelta(days=every) <= now)
        out.append({**dict(r), "balance": level(db, cid, r["id"]), "unwitnessed": len(unwitnessed(db, cid, r["id"])),
                    "last_check": last, "check_due": due})
    return out


def should_be_on(db, cid):
    """Stock items linked to a medicine marked controlled that are not on the register."""
    return db.execute("""SELECT DISTINCT s.id, s.name FROM drug_stock k JOIN drugs d ON d.id = k.drug_id JOIN stock_items s ON s.id = k.item_id
                         WHERE k.clinic_id = ? AND d.controlled = 1 AND s.active = 1
                           AND NOT EXISTS (SELECT 1 FROM cd_items c WHERE c.clinic_id = k.clinic_id AND c.item_id = s.id)
                         ORDER BY s.name, s.id""", (cid,)).fetchall()


def other_items(db, cid):
    """Active stock items a manager can put on the register."""
    return db.execute("""SELECT id, name FROM stock_items s WHERE clinic_id = ? AND active = 1
                         AND NOT EXISTS (SELECT 1 FROM cd_items c WHERE c.clinic_id = s.clinic_id AND c.item_id = s.id) ORDER BY name, id""",
                      (cid,)).fetchall()


# --------------------------------------------------------------------------------------------------------------------- the lines
_WHOM = (("dispense", """SELECT b.use_move_id AS move_id, d.patient_id, NULL AS case_id FROM dispense_batches b JOIN dispenses d ON d.id = b.dispense_id
                         WHERE d.clinic_id = ? AND d.item_id = ?"""),
         ("dispense", "SELECT stock_move_id AS move_id, patient_id, NULL AS case_id FROM dispenses WHERE clinic_id = ? AND item_id = ? AND stock_move_id IS NOT NULL"),
         ("owing", """SELECT b.use_move_id AS move_id, o.patient_id, NULL AS case_id FROM owing_batches b JOIN dispense_owings o ON o.id = b.owing_id
                      JOIN dispenses d ON d.id = o.dispense_id WHERE o.clinic_id = ? AND d.item_id = ?"""),
         ("theatre", """SELECT b.use_move_id AS move_id, u.patient_id, u.case_id FROM theatre_use_batches b JOIN theatre_item_uses u ON u.id = b.use_id
                        WHERE u.clinic_id = ? AND u.item_id = ?"""))


def _whom(db, cid, item_id):
    """For each move that supplied a person: the move id mapped to (where from, the person's id, the theatre case id)."""
    out = {}
    for source, sql in _WHOM:
        for r in db.execute(sql, (cid, item_id)):
            out.setdefault(r["move_id"], (source, r["patient_id"], r["case_id"]))
    return out


def lines(db, cid, item_id):
    """Every stock move of a register item, oldest first, with the running balance, who made it, who witnessed it and, for a move that
    supplied a person (a dispense, an owed rest handed over, or a theatre use), who it was for."""
    item = _item(db, cid, item_id)
    before = db.execute("SELECT before_move_id FROM cd_items WHERE id = ?", (item["cd_id"],)).fetchone()[0]
    whom = _whom(db, cid, item_id)
    names = {}
    out, balance = [], 0
    for r in db.execute("""SELECT m.id, m.qty, m.kind, m.moved_on, m.created_at, m.created_by, u.display_name AS made_name,
                                  w.witness_by, w.witnessed_at, wu.display_name AS witness_name
                           FROM stock_moves m LEFT JOIN users u ON u.id = m.created_by
                           LEFT JOIN cd_witnesses w ON w.move_id = m.id LEFT JOIN users wu ON wu.id = w.witness_by
                           WHERE m.clinic_id = ? AND m.item_id = ? ORDER BY m.id""", (cid, item_id)):
        balance += r["qty"]
        source, pid, case_id = whom.get(r["id"], (None, None, None))
        if pid is not None and pid not in names:
            p = db.execute("SELECT first_name, last_name FROM patients WHERE id = ? AND clinic_id = ?", (pid, cid)).fetchone()
            names[pid] = f"{p['first_name']} {p['last_name']}" if p else ""
        out.append({**dict(r), "balance": balance, "before_register": r["id"] <= before, "source": source, "patient_id": pid, "patient_name": names.get(pid, ""), "case_id": case_id})
    return out


def unwitnessed(db, cid, item_id=None):
    sql = """SELECT m.id, m.item_id, m.qty, m.kind, m.moved_on, m.created_by, s.name FROM stock_moves m JOIN cd_items c ON c.item_id = m.item_id
             AND c.clinic_id = m.clinic_id JOIN stock_items s ON s.id = m.item_id
             WHERE m.clinic_id = ? AND m.id > c.before_move_id AND NOT EXISTS (SELECT 1 FROM cd_witnesses w WHERE w.move_id = m.id)"""
    args = [cid]
    if item_id is not None:
        sql += " AND m.item_id = ?"
        args.append(item_id)
    return db.execute(sql + " ORDER BY m.id", args).fetchall()


def witness(db, clinic, user, move_id, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user, "Only clinical staff can witness a line of the register.")
    row = db.execute("""SELECT m.*, c.before_move_id FROM stock_moves m JOIN cd_items c ON c.item_id = m.item_id AND c.clinic_id = m.clinic_id
                        WHERE m.id = ? AND m.clinic_id = ?""", (move_id, cid)).fetchone() if _id(move_id) else None
    if not row:
        raise CDError("That line of the register was not found.")
    if row["id"] <= row["before_move_id"]:
        raise CDError("That line is from before the item was on the register, so it needs no witness.")
    if row["created_by"] == user["id"]:
        raise CDError("The person who made a move cannot witness it.")
    if db.execute("SELECT 1 FROM cd_witnesses WHERE move_id = ?", (move_id,)).fetchone():
        raise CDError("That line is already witnessed.")
    _begin(db)
    db.execute("INSERT INTO cd_witnesses(clinic_id, move_id, witness_by, witnessed_at) VALUES (?,?,?,?)", (cid, move_id, user["id"], to_str(now)))
    audit.log(db, cid, user["id"], "cd.witness", "stock_item", row["item_id"], row["kind"])


# ---------------------------------------------------------------------------------------------------------------------- the checks
def check(db, clinic, user, item_id, counted, now=None):
    """Count what is on the shelf. Returns the check's id. It counts once a second person confirms it."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user, "Only clinical staff can check the controlled drugs.")
    item = _item(db, cid, item_id)
    if not _id(counted) or not 0 <= counted <= MAX_COUNT:
        raise CDError("Give the number counted as a whole number from 0 to 999999.")
    if db.execute("SELECT 1 FROM cd_checks WHERE clinic_id = ? AND item_id = ? AND confirmed_by IS NULL", (cid, item["id"])).fetchone():
        raise CDError("A check of this item is waiting to be confirmed.")
    _begin(db)
    book = level(db, cid, item["id"])
    check_id = db.execute("""INSERT INTO cd_checks(clinic_id, item_id, book_qty, counted_qty, checked_by, checked_at) VALUES (?,?,?,?,?,?)""",
                          (cid, item["id"], book, counted, user["id"], to_str(now))).lastrowid
    audit.log(db, cid, user["id"], "cd.check", "stock_item", item["id"], "match" if book == counted else "differs")
    return check_id


def confirm(db, clinic, user, check_id, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user, "Only clinical staff can confirm a check.")
    row = db.execute("SELECT * FROM cd_checks WHERE id = ? AND clinic_id = ?", (check_id, cid)).fetchone() if _id(check_id) else None
    if not row:
        raise CDError("That check was not found.")
    if row["confirmed_by"] is not None:
        raise CDError("That check is already confirmed.")
    if row["checked_by"] == user["id"]:
        raise CDError("A second person confirms the check, not the person who counted.")
    _begin(db)
    db.execute("UPDATE cd_checks SET confirmed_by = ?, confirmed_at = ? WHERE id = ? AND confirmed_by IS NULL",
               (user["id"], to_str(max(now, parse_dt(row["checked_at"]))), row["id"]))
    audit.log(db, cid, user["id"], "cd.confirm", "stock_item", row["item_id"], "match" if row["book_qty"] == row["counted_qty"] else "differs")


def checks(db, cid, item_id, limit=20):
    return db.execute("""SELECT k.*, a.display_name AS checked_name, b.display_name AS confirmed_name FROM cd_checks k
                         JOIN users a ON a.id = k.checked_by LEFT JOIN users b ON b.id = k.confirmed_by
                         WHERE k.clinic_id = ? AND k.item_id = ? ORDER BY k.id DESC LIMIT ?""", (cid, item_id, limit)).fetchall()


def last_check(db, cid, item_id):
    return db.execute("""SELECT * FROM cd_checks WHERE clinic_id = ? AND item_id = ? AND confirmed_by IS NOT NULL
                         ORDER BY confirmed_at DESC, id DESC LIMIT 1""", (cid, item_id)).fetchone()


# ------------------------------------------------------------------------------------------------------------------- the interval
def interval(db, cid):
    row = db.execute("SELECT check_every_days FROM cd_settings WHERE clinic_id = ?", (cid,)).fetchone()
    return row["check_every_days"] if row else None


def set_interval(db, clinic, user, text):
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise CDError("Only a manager can set how often the controlled drugs are checked.")
    text = (text or "").strip() if isinstance(text, str) else None
    if text is None:
        raise CDError("Give the number of days from 1 to 31, or leave it blank.")
    if text == "":
        days = None
    elif text.isascii() and text.isdigit() and 1 <= int(text) <= MAX_INTERVAL:
        days = int(text)
    else:
        raise CDError("Give the number of days from 1 to 31, or leave it blank.")
    _begin(db)
    if db.execute("SELECT 1 FROM cd_settings WHERE clinic_id = ?", (cid,)).fetchone():
        db.execute("UPDATE cd_settings SET check_every_days = ? WHERE clinic_id = ?", (days, cid))
    else:
        db.execute("INSERT INTO cd_settings(clinic_id, check_every_days) VALUES (?,?)", (cid, days))
    audit.log(db, cid, user["id"], "cd.interval", "clinic", cid, "set" if days else "off")
