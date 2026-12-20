"""Implants and consumables used in a theatre case (version 0.176).

A manager keeps a theatre price list: a stock item, whether it is an implant or a consumable, and the price of one unit (0 when it is part of
the operation's price, as under a tariff group). During a case, a clinician records what was used. The stock goes down and the price goes on
the person's account as done work, as with medicines (0.83).

An implant is one unit at a time, taken from the delivery (lot) the clinician picks, in date and not recalled, so the lot that went into the
person is the one on the label. The lot comes from the delivery; when the delivery has no batch number, the clinician types the lot from the
label. A serial number, a device identifier (UDI) and the site can be added. The UK government intends that health institutions "log the
implant identification information, such as the UDI number (if any), onto the records of the patient implanted with the device" (response to
the consultation on the future regulation of medical devices, chapter 11), and the EU Medical Device Regulation (2017/745, article 27(9)) has
health institutions store the UDI of the class III implantable devices they were supplied with. A consumable is taken from the soonest-expiring
batches in date, and each batch is kept.

A manager can take a use back with a reason: the stock returns to its batches and the charge is voided. The implants page finds every person
given an implant from a lot, for a recall. The audit trail carries no serial, lot or reason."""
from . import audit, money, periodlock, permissions, stock, treatment
from .billing import _begin
from .theatre import TheatreError, _now
from .timeutil import now_local

KINDS = {"implant": "Implant", "consumable": "Consumable"}
CODE, CODE_NAME, CODE_CATEGORY = "THEATRE-ITEM", "Theatre item", "Theatre"
IN_ROOM = ("in_theatre", "operating", "finished")
MAX_QTY = 999


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _text(value, limit, message):
    value = " ".join(value.split()) if isinstance(value, str) else ""
    if len(value) > limit:
        raise TheatreError(message)
    return value


def _code(db, cid):
    row = db.execute("SELECT id FROM procedure_codes WHERE clinic_id = ? AND code = ?", (cid, CODE)).fetchone()
    if row:
        return row[0]
    return db.execute("INSERT INTO procedure_codes(clinic_id, code, name, category, fee_p, active) VALUES (?,?,?,?,0,0)",
                      (cid, CODE, CODE_NAME, CODE_CATEGORY)).lastrowid


# --------------------------------------------------------------------------------------------------------------------- price list
def set_price(db, clinic, user, item_id, kind, price_text, active=True):
    cid = clinic["id"]
    if user["role"] != "manager":
        raise TheatreError("Only a manager can change the theatre price list.")
    if not _id(item_id) or not db.execute("SELECT 1 FROM stock_items WHERE id = ? AND clinic_id = ? AND active = 1", (item_id, cid)).fetchone():
        raise TheatreError("Pick a stock item.")
    if kind not in KINDS:
        raise TheatreError("Say whether it is an implant or a consumable.")
    try:
        price = money.parse_money(price_text, clinic["currency"], allow_zero=True)
    except ValueError as exc:
        raise TheatreError(str(exc))
    db.execute("""INSERT INTO theatre_item_prices(clinic_id, item_id, kind, unit_price_p, active) VALUES (?,?,?,?,?)
                  ON CONFLICT(clinic_id, item_id) DO UPDATE SET kind = excluded.kind, unit_price_p = excluded.unit_price_p, active = excluded.active,
                  updated_at = datetime('now')""", (cid, item_id, kind, price, 1 if active else 0))
    audit.log(db, cid, user["id"], "theatre.item_price", "stock_item", item_id)


def price_list(db, cid, active_only=False):
    return db.execute(f"""SELECT t.*, s.name, s.unit FROM theatre_item_prices t JOIN stock_items s ON s.id = t.item_id
                          WHERE t.clinic_id = ? {"AND t.active = 1 AND s.active = 1" if active_only else ""} ORDER BY t.kind, s.name""", (cid,)).fetchall()


def _price(db, cid, item_id):
    if not _id(item_id):
        return None
    return db.execute("""SELECT t.*, s.name FROM theatre_item_prices t JOIN stock_items s ON s.id = t.item_id
                         WHERE t.clinic_id = ? AND t.item_id = ? AND t.active = 1 AND s.active = 1""", (cid, item_id)).fetchone()


# -------------------------------------------------------------------------------------------------------------------------- uses
def _case(db, cid, case_id):
    row = db.execute("SELECT * FROM theatre_cases WHERE id = ? AND clinic_id = ?", (case_id, cid)).fetchone() if _id(case_id) else None
    if not row:
        raise TheatreError("That case was not found.")
    return row


def use(db, clinic, user, case_id, item_id, qty=1, batch_id=None, lot=None, serial=None, udi=None, site=None, now=None):
    """Record an item used in a case. Returns the use's id."""
    cid = clinic["id"]
    if not permissions.can_clinical(user):
        raise TheatreError("Only clinical staff can record what was used.")
    case = _case(db, cid, case_id)
    if case["status"] not in IN_ROOM:
        raise TheatreError("Items are recorded while the person is in theatre.")
    p = _price(db, cid, item_id)
    if not p:
        raise TheatreError("Pick an item from the theatre price list.")
    if not _id(qty) or not 1 <= qty <= MAX_QTY:
        raise TheatreError("Give how many as a whole number from 1 to 999.")
    serial = _text(serial, 60, "Keep the serial number to 60 characters or fewer.")
    udi = _text(udi, 120, "Keep the device identifier to 120 characters or fewer.")
    site = _text(site, 60, "Keep the site to 60 characters or fewer.")
    day = _now(clinic, now).date().isoformat()
    amount = qty * p["unit_price_p"]
    _begin(db)
    if amount:
        periodlock.check(db, clinic, day, TheatreError)
    if p["kind"] == "implant":
        if qty != 1:
            raise TheatreError("Record one implant at a time.")
        good = {b["id"]: b for b in stock.usable(db, clinic, item_id)}
        if not _id(batch_id) or batch_id not in good:
            raise TheatreError("Pick the lot the implant came from: in date, not recalled and with stock left.")
        batch = good[batch_id]
        try:
            typed = stock._batch_no(lot)
        except stock.StockError as exc:
            raise TheatreError(str(exc))
        lot_no = batch["batch_no"] or typed
        if not lot_no:
            raise TheatreError("This delivery has no batch number. Type the lot number from the implant's label.")
        try:
            move_id = stock.move(db, clinic, user["id"], item_id, "use", 1, note="Used in theatre", from_move_id=batch_id)
        except (stock.StockError, LookupError) as exc:
            raise TheatreError(str(exc) if isinstance(exc, stock.StockError) else "Pick a stock item.")
        taken = [(move_id, batch, 1)]
    else:
        if lot or serial or udi:
            raise TheatreError("A lot, serial number or device identifier goes with an implant.")
        lot_no = None
        try:
            taken = stock.take(db, clinic, user["id"], item_id, qty, note="Used in theatre")
        except (stock.StockError, LookupError) as exc:
            raise TheatreError(str(exc) if isinstance(exc, stock.StockError) else "Pick a stock item.")
    proc_id = None
    if amount:
        proc_id = db.execute("""INSERT INTO procedures(clinic_id, patient_id, code_id, status, fee_p, planned_on, done_on, created_by)
                                VALUES (?,?,?,'done',?,?,?,?)""", (cid, case["patient_id"], _code(db, cid), amount, day, day, user["id"])).lastrowid
    use_id = db.execute("""INSERT INTO theatre_item_uses(clinic_id, case_id, patient_id, item_id, kind, qty, unit_price_p, amount_p, procedure_id, lot,
                           serial, udi, site, used_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (cid, case_id, case["patient_id"], item_id, p["kind"], qty, p["unit_price_p"], amount, proc_id, lot_no, serial, udi, site,
                         user["id"])).lastrowid
    for use_move, b, n in taken:
        db.execute("""INSERT INTO theatre_use_batches(clinic_id, use_id, batch_move_id, use_move_id, qty, batch_no, expires_on) VALUES (?,?,?,?,?,?,?)""",
                   (cid, use_id, b["id"], use_move, n, b["batch_no"], b["expires_on"]))
    audit.log(db, cid, user["id"], "theatre.item_use", "theatre_case", case_id, f"{p['kind']}, {qty} units")
    return use_id


def take_back(db, clinic, user, use_id, reason):
    """A use recorded in error: the stock returns to its batches and the charge is voided. Managers only."""
    cid = clinic["id"]
    if user["role"] != "manager":
        raise TheatreError("Only a manager can take back an item.")
    row = db.execute("SELECT * FROM theatre_item_uses WHERE id = ? AND clinic_id = ?", (use_id, cid)).fetchone() if _id(use_id) else None
    if not row:
        raise TheatreError("That item use was not found.")
    if row["status"] != "used":
        raise TheatreError("That item is already taken back.")
    reason = _text(reason, 200, "Keep the reason to 200 characters or fewer.")
    if len(reason) < 3:
        raise TheatreError("Say why it is being taken back.")
    _begin(db)
    if row["procedure_id"]:
        work = db.execute("SELECT status FROM procedures WHERE id = ? AND clinic_id = ?", (row["procedure_id"], cid)).fetchone()
        if work and work["status"] == "done":
            try:
                treatment.void(db, cid, user["id"], row["procedure_id"], "Taken back from theatre")
            except treatment.TreatmentError as exc:
                raise TheatreError(str(exc))
    try:
        for p in db.execute("SELECT batch_move_id, qty FROM theatre_use_batches WHERE clinic_id = ? AND use_id = ? ORDER BY id", (cid, row["id"])).fetchall():
            stock.move(db, clinic, user["id"], row["item_id"], "adjust", p["qty"], note="Taken back from theatre", from_move_id=p["batch_move_id"])
    except (stock.StockError, LookupError) as exc:
        raise TheatreError(str(exc) if isinstance(exc, stock.StockError) else "Pick a stock item.")
    db.execute("UPDATE theatre_item_uses SET status = 'returned', returned_by = ?, returned_at = datetime('now'), return_reason = ? WHERE id = ?",
               (user["id"], reason, row["id"]))
    audit.log(db, cid, user["id"], "theatre.item_return", "theatre_case", row["case_id"], f"{row['qty']} units")


def for_case(db, cid, case_id):
    return db.execute("""SELECT u.*, s.name, s.unit, us.display_name AS used_name FROM theatre_item_uses u JOIN stock_items s ON s.id = u.item_id
                         LEFT JOIN users us ON us.id = u.used_by WHERE u.clinic_id = ? AND u.case_id = ? ORDER BY u.id""", (cid, case_id)).fetchall()


def implants_for_patient(db, cid, pid):
    return db.execute("""SELECT u.*, s.name, c.procedure_name, c.started_at FROM theatre_item_uses u JOIN stock_items s ON s.id = u.item_id
                         JOIN theatre_cases c ON c.id = u.case_id WHERE u.clinic_id = ? AND u.patient_id = ? AND u.kind = 'implant' AND u.status = 'used'
                         ORDER BY u.id""", (cid, pid)).fetchall()


def by_lot(db, cid, lot):
    """Everyone given an implant from this lot (letters and digits as on the label, any case), for a recall."""
    try:
        lot = stock._batch_no(lot)
    except stock.StockError as exc:
        raise TheatreError(str(exc))
    if not lot:
        return []
    return db.execute("""SELECT u.*, s.name, p.first_name, p.last_name, c.procedure_name FROM theatre_item_uses u JOIN stock_items s ON s.id = u.item_id
                         JOIN patients p ON p.id = u.patient_id AND p.clinic_id = u.clinic_id JOIN theatre_cases c ON c.id = u.case_id
                         WHERE u.clinic_id = ? AND u.kind = 'implant' AND u.status = 'used' AND u.lot = ? ORDER BY u.id""", (cid, lot)).fetchall()
