"""Pharmacy dispensing (version 0.83). A medicine on the clinic's drug list is linked to one stock item and given a price per unit. A
pharmacist then dispenses one prescription item: the stock goes down, the price goes onto the person's account as finished work ("Medicine")
when it is above zero, and a record says what was handed over. The quantity and price are copied onto that record, so a later price change
never changes it. An item has one live dispense at a time. A manager can take a dispense back: the stock comes back and the charge is voided,
and the item can then be dispensed again. A controlled medicine can only be dispensed by a manager.
The money goes through the ordinary account, so a closed accounting period refuses a charge dated inside it.
Audit entries say what happened and never carry words typed by anyone.

From version 0.88 each medicine is checked again at the moment it is handed over, against the person's allergies and medicines as they are
now, with the same checks used when a prescription is written. An allergy recorded after the prescription was written is caught here. A stop
warning blocks the dispense unless a dentist or a manager writes why it is right to go ahead. The number of stops and that reason are kept on
the dispense. The checks are a safety net, not a replacement for clinical judgement: they look for plain words in the record.

From version 0.219 a manager can give a medicine a new price from a given day. A dispense uses the latest price that started on or before its
day; before the first one, or with none, the price on the link. The price is still copied onto the dispense, so a later change never alters
one already made.

From version 0.220 a manager can also give a medicine a price per unit for one payer (an insurer, a company scheme or the NHIS), from a given
day. On a claim to that payer, a medicine line is allowed at the payer's price in force on the day it was handed over, times the quantity,
in place of the payer's single price for "Medicine". The person's account is still charged the clinic's own price; a contracted payer's
difference is written off as for any treatment."""
import datetime

from . import audit, money, periodlock, permissions, prescriptions as rx, stock, treatment
from .billing import _begin
from .timeutil import now_local

CODE, CODE_NAME, CODE_CATEGORY = "MEDICINE", "Medicine", "Pharmacy"
WAITING_DAYS = 30
REASON_MIN, REASON_MAX = 3, 300
STOP_ASK = "This medicine has a safety warning for this person. Ask a dentist or a manager to check it."
STOP_REASON = "This medicine has a safety warning for this person. Write why it is right to hand it over, or do not dispense it."


class PharmacyError(Exception):
    pass


def _today(clinic):
    return now_local(clinic["timezone"]).date()


def get_link(db, cid, drug_id):
    if not isinstance(drug_id, int):
        return None
    return db.execute("SELECT * FROM drug_stock WHERE clinic_id = ? AND drug_id = ?", (cid, drug_id)).fetchone()


def link(db, clinic, user_id, drug_id, item_id, price_text):
    """Link a medicine to the stock item it is dispensed from, with the price of one unit."""
    cid = clinic["id"]
    if not isinstance(drug_id, int) or isinstance(drug_id, bool) or not db.execute(
            "SELECT 1 FROM drugs WHERE id = ? AND clinic_id = ?", (drug_id, cid)).fetchone():
        raise PharmacyError("Pick a medicine from the clinic's list.")
    if not isinstance(item_id, int) or isinstance(item_id, bool) or not db.execute(
            "SELECT 1 FROM stock_items WHERE id = ? AND clinic_id = ? AND active = 1", (item_id, cid)).fetchone():
        raise PharmacyError("Pick a stock item.")
    try:
        price = money.parse_money(price_text, clinic["currency"], allow_zero=True)
    except ValueError as exc:
        raise PharmacyError(str(exc))
    db.execute("""INSERT INTO drug_stock(clinic_id, drug_id, item_id, unit_price_p) VALUES (?,?,?,?)
                  ON CONFLICT(drug_id) DO UPDATE SET item_id = excluded.item_id, unit_price_p = excluded.unit_price_p, updated_at = datetime('now')""",
               (cid, drug_id, item_id, price))
    audit.log(db, cid, user_id, "pharmacy.link", "drug", drug_id)


def price_on(db, cid, drug_id, day):
    """The price of one unit on a day: the latest dated price that started on or before it, else the price on the link. None when unlinked."""
    lk = get_link(db, cid, drug_id)
    if not lk:
        return None
    dated = db.execute("""SELECT unit_price_p FROM drug_price_changes WHERE clinic_id = ? AND drug_id = ? AND effective_from <= ?
                          ORDER BY effective_from DESC LIMIT 1""", (cid, drug_id, str(day)[:10])).fetchone()
    return dated["unit_price_p"] if dated else lk["unit_price_p"]


def price_changes(db, cid, drug_id=None):
    """The dated prices, by medicine and day (one medicine's, or every medicine's)."""
    sql = "SELECT * FROM drug_price_changes WHERE clinic_id = ?" + (" AND drug_id = ?" if drug_id is not None else "") + " ORDER BY drug_id, effective_from"
    return db.execute(sql, (cid,) + ((drug_id,) if drug_id is not None else ())).fetchall()


def schedule_price(db, clinic, user, drug_id, day_text, price_text):
    """A new price for one unit from a given day. The same day again changes that price."""
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise PharmacyError("Only a manager can change a medicine's price.")
    if isinstance(drug_id, bool) or not get_link(db, cid, drug_id):
        raise PharmacyError("Link the medicine to a stock item first.")
    day_text = _day_text(day_text)
    try:
        price = money.parse_money(price_text, clinic["currency"], allow_zero=True)
    except ValueError as exc:
        raise PharmacyError(str(exc))
    _begin(db)
    row = db.execute("SELECT id FROM drug_price_changes WHERE clinic_id = ? AND drug_id = ? AND effective_from = ?", (cid, drug_id, day_text)).fetchone()
    if row:
        db.execute("UPDATE drug_price_changes SET unit_price_p = ?, created_by = ? WHERE id = ?", (price, user["id"], row["id"]))
        pid = row["id"]
    else:
        pid = db.execute("""INSERT INTO drug_price_changes(clinic_id, drug_id, effective_from, unit_price_p, created_by) VALUES (?,?,?,?,?)""",
                         (cid, drug_id, day_text, price, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "pharmacy.price_change", "drug", drug_id, day_text)
    return pid


def remove_price_change(db, clinic, user, change_id):
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise PharmacyError("Only a manager can change a medicine's price.")
    row = db.execute("SELECT * FROM drug_price_changes WHERE id = ? AND clinic_id = ?", (change_id, cid)).fetchone() \
        if isinstance(change_id, int) and not isinstance(change_id, bool) else None
    if not row:
        raise PharmacyError("That price change was not found.")
    _begin(db)
    db.execute("DELETE FROM drug_price_changes WHERE id = ?", (row["id"],))
    audit.log(db, cid, user["id"], "pharmacy.price_change_remove", "drug", row["drug_id"], row["effective_from"])


def payer_price_on(db, cid, drug_id, payer_id, day):
    """What a payer allows for one unit on a day: its latest dated price that started on or before it. None when it has none."""
    row = db.execute("""SELECT unit_price_p FROM drug_payer_prices WHERE clinic_id = ? AND drug_id = ? AND payer_id = ? AND effective_from <= ?
                        ORDER BY effective_from DESC LIMIT 1""", (cid, drug_id, payer_id, str(day)[:10])).fetchone()
    return row["unit_price_p"] if row else None


def payer_prices(db, cid, drug_id=None):
    """Every payer's dated prices, by medicine, payer and day (one medicine's, or every medicine's)."""
    sql = ("SELECT pp.*, p.name AS payer_name FROM drug_payer_prices pp JOIN payers p ON p.id = pp.payer_id WHERE pp.clinic_id = ?"
           + (" AND pp.drug_id = ?" if drug_id is not None else "") + " ORDER BY pp.drug_id, p.name, pp.payer_id, pp.effective_from")
    return db.execute(sql, (cid,) + ((drug_id,) if drug_id is not None else ())).fetchall()


def _day_text(day_text):
    day_text = day_text.strip() if isinstance(day_text, str) else ""
    try:
        day = datetime.date.fromisoformat(day_text)
    except ValueError:
        raise PharmacyError("Give the day the price starts as 2026-12-31.")
    if day.isoformat() != day_text or day.year < 2000:
        raise PharmacyError("Give the day the price starts as 2026-12-31.")
    return day_text


def set_payer_price(db, clinic, user, drug_id, payer_id, day_text, price_text):
    """One payer's price for one unit of a medicine from a given day. The same payer and day again changes that price."""
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise PharmacyError("Only a manager can change a medicine's price.")
    if isinstance(drug_id, bool) or not get_link(db, cid, drug_id):
        raise PharmacyError("Link the medicine to a stock item first.")
    payer = db.execute("SELECT id FROM payers WHERE id = ? AND clinic_id = ? AND active = 1", (payer_id, cid)).fetchone() \
        if isinstance(payer_id, int) and not isinstance(payer_id, bool) else None
    if not payer:
        raise PharmacyError("Pick a payer from the list.")
    day_text = _day_text(day_text)
    try:
        price = money.parse_money(price_text, clinic["currency"], allow_zero=True)
    except ValueError as exc:
        raise PharmacyError(str(exc))
    _begin(db)
    row = db.execute("SELECT id FROM drug_payer_prices WHERE clinic_id = ? AND drug_id = ? AND payer_id = ? AND effective_from = ?",
                     (cid, drug_id, payer_id, day_text)).fetchone()
    if row:
        db.execute("UPDATE drug_payer_prices SET unit_price_p = ?, created_by = ? WHERE id = ?", (price, user["id"], row["id"]))
        pid = row["id"]
    else:
        pid = db.execute("""INSERT INTO drug_payer_prices(clinic_id, drug_id, payer_id, effective_from, unit_price_p, created_by)
                            VALUES (?,?,?,?,?,?)""", (cid, drug_id, payer_id, day_text, price, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "pharmacy.payer_price", "drug", drug_id, f"payer {payer_id} from {day_text}")
    return pid


def remove_payer_price(db, clinic, user, price_id):
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise PharmacyError("Only a manager can change a medicine's price.")
    row = db.execute("SELECT * FROM drug_payer_prices WHERE id = ? AND clinic_id = ?", (price_id, cid)).fetchone() \
        if isinstance(price_id, int) and not isinstance(price_id, bool) else None
    if not row:
        raise PharmacyError("That price change was not found.")
    _begin(db)
    db.execute("DELETE FROM drug_payer_prices WHERE id = ?", (row["id"],))
    audit.log(db, cid, user["id"], "pharmacy.payer_price_remove", "drug", row["drug_id"], f"payer {row['payer_id']} from {row['effective_from']}")


def payer_allowed(db, cid, payer_id, procedure_id, day):
    """What a payer allows for a medicine charge (a dispense, or the rest of one handed over later): the quantity times the payer's price
    for that medicine on the day. None when the charge is not a medicine or the payer has no price for it, so the usual price applies."""
    row = db.execute("""SELECT d.qty - COALESCE((SELECT SUM(o.owed_qty) FROM dispense_owings o WHERE o.dispense_id = d.id AND o.status = 'supplied'), 0)
                               AS qty, i.drug_id
                        FROM dispenses d JOIN prescription_items i ON i.id = d.prescription_item_id
                        WHERE d.clinic_id = ? AND d.procedure_id = ?""", (cid, procedure_id)).fetchone()     # the rest handed over later has its own charge
    if not row:
        row = db.execute("""SELECT o.owed_qty AS qty, i.drug_id FROM dispense_owings o JOIN dispenses d ON d.id = o.dispense_id
                            JOIN prescription_items i ON i.id = d.prescription_item_id
                            WHERE o.clinic_id = ? AND o.procedure_id = ?""", (cid, procedure_id)).fetchone()
    if not row or row["drug_id"] is None:
        return None
    price = payer_price_on(db, cid, row["drug_id"], payer_id, day)
    return None if price is None else row["qty"] * price


def links(db, cid):
    """Every medicine on the list with its link, if any, for the set-up page."""
    return db.execute(
        """SELECT d.id AS drug_id, d.name, d.strength, d.form, d.controlled, d.active, s.item_id, s.unit_price_p, i.name AS item_name, i.unit AS item_unit
           FROM drugs d LEFT JOIN drug_stock s ON s.drug_id = d.id LEFT JOIN stock_items i ON i.id = s.item_id
           WHERE d.clinic_id = ? ORDER BY d.name, d.strength""", (cid,)).fetchall()


def _item(db, cid, item_id):
    if not isinstance(item_id, int) or isinstance(item_id, bool):
        return None
    return db.execute(
        """SELECT i.*, r.patient_id, r.status AS rx_status, r.id AS rx_id
           FROM prescription_items i JOIN prescriptions r ON r.id = i.prescription_id
           WHERE i.id = ? AND i.clinic_id = ? AND r.clinic_id = ?""", (item_id, cid, cid)).fetchone()


def get_item(db, cid, item_id):
    return _item(db, cid, item_id)


def get_dispense(db, cid, dispense_id):
    if not isinstance(dispense_id, int) or isinstance(dispense_id, bool):
        return None
    return db.execute("SELECT * FROM dispenses WHERE id = ? AND clinic_id = ?", (dispense_id, cid)).fetchone()


def _code(db, cid):
    row = db.execute("SELECT id FROM procedure_codes WHERE clinic_id = ? AND code = ?", (cid, CODE)).fetchone()
    if row:
        return row[0]
    return db.execute("INSERT INTO procedure_codes(clinic_id, code, name, category, fee_p, active) VALUES (?,?,?,?,0,0)",
                      (cid, CODE, CODE_NAME, CODE_CATEGORY)).lastrowid


def item_checks(db, cid, item):
    """The prescribing checks for one prescription item, run against the person's record as it is now. The controlled-drug note is left
    out here: the queue already marks a controlled medicine, and only a manager can dispense one."""
    drug = rx.get_drug(db, cid, item["drug_id"]) if item["drug_id"] else None
    row = {"name": drug["name"] if drug else item["name"], "drug_class": drug["drug_class"] if drug else "other", "controlled": 0}
    return rx.checks(db, cid, item["patient_id"], [row])


def dispense(db, clinic, user, item_id, qty, reason=None):
    """Hand over one prescription item. Returns the id of the dispense. reason is needed only when the checks give a stop warning."""
    cid = clinic["id"]
    if type(qty) is not int or qty <= 0:
        raise PharmacyError("Enter how many were handed over.")
    _begin(db)
    item = _item(db, cid, item_id)
    if not item:
        raise PharmacyError("That prescription item was not found.")
    if item["rx_status"] != "issued":
        raise PharmacyError("That prescription is cancelled.")
    if db.execute("SELECT 1 FROM dispenses WHERE prescription_item_id = ? AND status = 'dispensed'", (item["id"],)).fetchone():
        raise PharmacyError("That medicine has already been dispensed.")
    lk = get_link(db, cid, item["drug_id"])
    if not lk:
        raise PharmacyError("This medicine is not linked to a stock item. Ask a manager to link it first.")
    if item["controlled"] and user["role"] != "manager":
        raise PharmacyError("Only a manager can dispense a controlled medicine.")
    stops = sum(1 for w in item_checks(db, cid, item) if w["level"] == "stop")
    kept_reason = None
    if stops:
        if not permissions.can_sign(user):
            raise PharmacyError(STOP_ASK)
        kept_reason = reason.strip()[:REASON_MAX] if isinstance(reason, str) else ""
        if len(kept_reason) < REASON_MIN:
            raise PharmacyError(STOP_REASON)
    today = _today(clinic).isoformat()
    price = price_on(db, cid, item["drug_id"], today)                     # 0.219: the price in force today
    amount = qty * price
    if amount:
        periodlock.check(db, clinic, today, PharmacyError)
    try:
        taken = stock.take(db, clinic, user["id"], lk["item_id"], qty, note="Dispensed")     # 0.107: in-date, not recalled, soonest expiry first
    except (stock.StockError, LookupError) as exc:
        raise PharmacyError(str(exc) if isinstance(exc, stock.StockError) else "Pick a stock item.")
    move_id = taken[0][0]
    proc_id = None
    if amount:
        proc_id = db.execute(
            """INSERT INTO procedures(clinic_id, patient_id, code_id, status, fee_p, planned_on, done_on, created_by)
               VALUES (?,?,?,'done',?,?,?,?)""", (cid, item["patient_id"], _code(db, cid), amount, today, today, user["id"])).lastrowid
    did = db.execute(
        """INSERT INTO dispenses(clinic_id, prescription_item_id, patient_id, item_id, qty, unit_price_p, amount_p, procedure_id, stock_move_id, dispensed_by,
                                safety_stops, safety_reason)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (cid, item["id"], item["patient_id"], lk["item_id"], qty, price, amount, proc_id, move_id, user["id"], stops, kept_reason)).lastrowid
    for use_id, batch, n in taken:
        db.execute("""INSERT INTO dispense_batches(clinic_id, dispense_id, batch_move_id, use_move_id, qty, batch_no, expires_on) VALUES (?,?,?,?,?,?,?)""",
                   (cid, did, batch["id"], use_id, n, batch["batch_no"], batch["expires_on"]))
    audit.log(db, cid, user["id"], "pharmacy.dispense", "patient", item["patient_id"], f"{qty} units" + (", safety warning overridden" if stops else ""))
    return did


def return_dispense(db, clinic, user, dispense_id, reason):
    """Take a dispense back: the stock returns and the charge is voided. Managers only."""
    cid = clinic["id"]
    if user["role"] != "manager":
        raise PharmacyError("Only a manager can take a dispense back.")
    row = get_dispense(db, cid, dispense_id)
    if not row:
        raise PharmacyError("That dispense was not found.")
    reason = reason.strip() if isinstance(reason, str) else ""
    if len(reason) < 3:
        raise PharmacyError("Say why it is being taken back.")
    if row["status"] != "dispensed":
        raise PharmacyError("That dispense is already taken back.")
    _begin(db)
    if row["procedure_id"]:
        work = db.execute("SELECT status FROM procedures WHERE id = ? AND clinic_id = ?", (row["procedure_id"], cid)).fetchone()
        if work and work["status"] == "done":
            try:
                treatment.void(db, cid, user["id"], row["procedure_id"], reason)
            except treatment.TreatmentError as exc:
                raise PharmacyError(str(exc))
    try:
        parts = db.execute("SELECT batch_move_id, qty FROM dispense_batches WHERE clinic_id = ? AND dispense_id = ? ORDER BY id", (cid, row["id"])).fetchall()
        if parts:                                                    # 0.107: each part goes back to the batch it came from
            for p in parts:
                stock.move(db, clinic, user["id"], row["item_id"], "adjust", p["qty"], note="Taken back from a dispense", from_move_id=p["batch_move_id"])
        else:                                                        # dispensed before 0.107
            stock.move(db, clinic, user["id"], row["item_id"], "adjust", row["qty"], note="Taken back from a dispense")
    except (stock.StockError, LookupError) as exc:
        raise PharmacyError(str(exc) if isinstance(exc, stock.StockError) else "Pick a stock item.")
    from . import owings
    owings.on_return(db, clinic, user, row["id"], reason)                                              # 0.179: the rest's charge and an open owing
    db.execute("UPDATE dispenses SET status = 'returned', returned_by = ?, returned_at = datetime('now') WHERE id = ? AND clinic_id = ?",
               (user["id"], row["id"], cid))
    audit.log(db, cid, user["id"], "pharmacy.return", "patient", row["patient_id"], f"{row['qty']} units")


def waiting(db, clinic):
    """Items on issued prescriptions (last 30 days) with no live dispense, oldest first."""
    cid = clinic["id"]
    since = (_today(clinic) - datetime.timedelta(days=WAITING_DAYS)).isoformat()
    rows = db.execute(
        """SELECT i.id AS item_id, i.drug_id, i.name, i.strength, i.form, i.dose, i.quantity, i.controlled, r.id AS rx_id, r.issued_on, r.patient_id,
                  p.first_name, p.last_name, s.item_id AS stock_item_id, s.unit_price_p, st.unit AS unit
           FROM prescription_items i JOIN prescriptions r ON r.id = i.prescription_id JOIN patients p ON p.id = r.patient_id
           LEFT JOIN drug_stock s ON s.drug_id = i.drug_id AND s.clinic_id = r.clinic_id LEFT JOIN stock_items st ON st.id = s.item_id
           WHERE r.clinic_id = ? AND i.clinic_id = ? AND r.status = 'issued' AND r.issued_on >= ?
             AND NOT EXISTS (SELECT 1 FROM dispenses d WHERE d.prescription_item_id = i.id AND d.status = 'dispensed')
           ORDER BY r.issued_on, r.id, i.id""", (cid, cid, since)).fetchall()
    out = []
    for r in rows:
        linked = r["stock_item_id"] is not None
        warnings = item_checks(db, cid, r)
        out.append({"item_id": r["item_id"], "rx_id": r["rx_id"], "patient_id": r["patient_id"], "patient": f"{r['first_name']} {r['last_name']}",
                    "issued_on": r["issued_on"], "name": r["name"], "strength": r["strength"], "form": r["form"], "dose": r["dose"],
                    "quantity": r["quantity"], "controlled": r["controlled"], "linked": linked, "unit": r["unit"],
                    "unit_price_p": price_on(db, cid, r["drug_id"], _today(clinic)) if linked else None,
                    "in_stock": stock.level(db, cid, r["stock_item_id"]) if linked else None,
                    "in_date": sum(b["qty"] for b in stock.usable(db, clinic, r["stock_item_id"])) if linked else None,
                    "warnings": warnings, "stop": any(w["level"] == "stop" for w in warnings)})
    return out


def recent(db, clinic, limit=30):
    """What was dispensed lately, newest first, including what was taken back."""
    return db.execute(
        """SELECT d.*, i.name, i.strength, i.form, p.first_name, p.last_name, st.unit AS unit
           FROM dispenses d JOIN prescription_items i ON i.id = d.prescription_item_id JOIN patients p ON p.id = d.patient_id
           JOIN stock_items st ON st.id = d.item_id
           WHERE d.clinic_id = ? ORDER BY d.id DESC LIMIT ?""", (clinic["id"], limit)).fetchall()
