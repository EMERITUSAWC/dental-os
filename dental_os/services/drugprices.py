"""Medicine prices by day and by payer (version 0.219). A medicine has one price for a unit from the pharmacy set-up (0.83). From 0.219 a
manager can give the clinic's price a start day, so a rise on the first of the month is set up ahead of time, and can give a payer such as
the NHIA its own price for a medicine from a day.

The clinic's price in force on the day a medicine is handed over is what the person is charged, and the dispense keeps it for ever. A payer's
price never changes what the person is charged. It is what a claim for that dispense works from, for the number of units handed over, as a
payer's price for a treatment already does. Before the first dated price the single price of the set-up applies, and a payer with no price for a
medicine on that day is claimed from at the clinic's price. Prices for other clinics are never read.
The audit trail says what happened and never carries a price or any words typed by anyone."""
import datetime
import re

from . import audit, money
from .billing import _begin

FIRST_DAY, LAST_DAY = "2000-01-01", "2100-12-31"


class DrugPriceError(Exception):
    pass


def _day(value):
    text = value.strip() if isinstance(value, str) else ""
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            raise ValueError
        datetime.date.fromisoformat(text)
    except ValueError:
        raise DrugPriceError("Give the day the price starts, as year-month-day, for example 2026-08-01.")
    if not FIRST_DAY <= text <= LAST_DAY:
        raise DrugPriceError("Give the day the price starts, between 2000 and 2100.")
    return text


def _price(clinic, text):
    if not isinstance(text, str):
        raise DrugPriceError("Enter the price of one unit.")
    try:
        return money.parse_money(text, clinic["currency"], allow_zero=True)
    except ValueError as exc:
        raise DrugPriceError(str(exc))


def _linked_drug(db, cid, drug_id):
    if type(drug_id) is not int or not db.execute("SELECT 1 FROM drugs WHERE id = ? AND clinic_id = ?", (drug_id, cid)).fetchone():
        raise DrugPriceError("Pick a medicine from the clinic's list.")
    if not db.execute("SELECT 1 FROM drug_stock WHERE drug_id = ? AND clinic_id = ?", (drug_id, cid)).fetchone():
        raise DrugPriceError("Link this medicine to a stock item first, on the pharmacy set-up.")


def _payer(db, cid, payer_id):
    if type(payer_id) is not int or not db.execute("SELECT 1 FROM payers WHERE id = ? AND clinic_id = ? AND active = 1", (payer_id, cid)).fetchone():
        raise DrugPriceError("Pick a payer from the list.")


# ----------------------------------------------------------------------------------------------------------------------- what applies on a day
def clinic_price_on(db, cid, drug_id, day):
    """The clinic's price of one unit on a day: the latest dated price that started on or before it, else the single price of the set-up.
    None when the medicine is not linked."""
    dated = db.execute("""SELECT unit_price_p FROM drug_price_changes WHERE clinic_id = ? AND drug_id = ? AND effective_from <= ?
                          ORDER BY effective_from DESC LIMIT 1""", (cid, drug_id, str(day)[:10])).fetchone()
    if dated:
        return dated["unit_price_p"]
    row = db.execute("SELECT unit_price_p FROM drug_stock WHERE clinic_id = ? AND drug_id = ?", (cid, drug_id)).fetchone()
    return row["unit_price_p"] if row else None


def payer_price_on(db, cid, payer_id, drug_id, day):
    """What a payer allows for one unit on a day: the latest price that started on or before it. None when the payer has none."""
    row = db.execute("""SELECT unit_price_p FROM payer_drug_prices WHERE clinic_id = ? AND payer_id = ? AND drug_id = ? AND effective_from <= ?
                        ORDER BY effective_from DESC LIMIT 1""", (cid, payer_id, drug_id, str(day)[:10])).fetchone()
    return row["unit_price_p"] if row else None


def clinic_changes(db, cid):
    """The clinic's dated prices with the medicine, in name and day order."""
    return db.execute("""SELECT c.id, c.drug_id, c.effective_from, c.unit_price_p, d.name, d.strength, d.form FROM drug_price_changes c
                         JOIN drugs d ON d.id = c.drug_id WHERE c.clinic_id = ? ORDER BY d.name, d.strength, c.drug_id, c.effective_from""", (cid,)).fetchall()


def payer_changes(db, cid):
    """Every payer's dated prices with the payer and medicine, in payer, medicine and day order."""
    return db.execute("""SELECT c.id, c.payer_id, c.drug_id, c.effective_from, c.unit_price_p, p.name AS payer, d.name, d.strength, d.form
                         FROM payer_drug_prices c JOIN payers p ON p.id = c.payer_id JOIN drugs d ON d.id = c.drug_id
                         WHERE c.clinic_id = ? ORDER BY p.name, c.payer_id, d.name, d.strength, c.drug_id, c.effective_from""", (cid,)).fetchall()


# ----------------------------------------------------------------------------------------------------------------------- changes
def schedule_clinic_price(db, clinic, user_id, drug_id, text, effective_from):
    """Give a medicine a price for the clinic that starts on a day. The same day again changes that price. Dispenses already made never change."""
    cid = clinic["id"]
    _begin(db)
    _linked_drug(db, cid, drug_id)
    day, price = _day(effective_from), _price(clinic, text)
    row = db.execute("SELECT id FROM drug_price_changes WHERE drug_id = ? AND effective_from = ?", (drug_id, day)).fetchone()
    if row:
        db.execute("UPDATE drug_price_changes SET unit_price_p = ?, created_by = ? WHERE id = ?", (price, user_id, row["id"]))
        change_id, outcome = row["id"], "changed"
    else:
        change_id, outcome = db.execute("INSERT INTO drug_price_changes(clinic_id, drug_id, effective_from, unit_price_p, created_by) VALUES (?,?,?,?,?)",
                                        (cid, drug_id, day, price, user_id)).lastrowid, "new"
    audit.log(db, cid, user_id, "pharmacy.price_change", "drug", drug_id, outcome)
    return change_id


def remove_clinic_change(db, clinic, user_id, change_id):
    cid = clinic["id"]
    _begin(db)
    row = db.execute("SELECT id, drug_id FROM drug_price_changes WHERE id = ? AND clinic_id = ?", (change_id if type(change_id) is int else -1, cid)).fetchone()
    if not row:
        raise DrugPriceError("That price was not found.")
    db.execute("DELETE FROM drug_price_changes WHERE id = ?", (row["id"],))
    audit.log(db, cid, user_id, "pharmacy.price_remove", "drug", row["drug_id"])


def schedule_payer_price(db, clinic, user_id, payer_id, drug_id, text, effective_from):
    """Give a payer a price for a medicine that starts on a day. The same day again changes that price. Claims already made never change."""
    cid = clinic["id"]
    _begin(db)
    _payer(db, cid, payer_id)
    _linked_drug(db, cid, drug_id)
    day, price = _day(effective_from), _price(clinic, text)
    row = db.execute("SELECT id FROM payer_drug_prices WHERE payer_id = ? AND drug_id = ? AND effective_from = ?", (payer_id, drug_id, day)).fetchone()
    if row:
        db.execute("UPDATE payer_drug_prices SET unit_price_p = ?, created_by = ? WHERE id = ?", (price, user_id, row["id"]))
        change_id, outcome = row["id"], "changed"
    else:
        change_id, outcome = db.execute("""INSERT INTO payer_drug_prices(clinic_id, payer_id, drug_id, effective_from, unit_price_p, created_by)
                                           VALUES (?,?,?,?,?,?)""", (cid, payer_id, drug_id, day, price, user_id)).lastrowid, "new"
    audit.log(db, cid, user_id, "pharmacy.payer_price", "payer", payer_id, outcome)
    return change_id


def remove_payer_change(db, clinic, user_id, change_id):
    cid = clinic["id"]
    _begin(db)
    row = db.execute("SELECT id, payer_id FROM payer_drug_prices WHERE id = ? AND clinic_id = ?", (change_id if type(change_id) is int else -1, cid)).fetchone()
    if not row:
        raise DrugPriceError("That price was not found.")
    db.execute("DELETE FROM payer_drug_prices WHERE id = ?", (row["id"],))
    audit.log(db, cid, user_id, "pharmacy.payer_price_remove", "payer", row["payer_id"])


def dispense_allowed(db, cid, payer_id, procedure_id, day):
    """What a payer allows for a medicine that was handed over: its price on that day times the units handed over. None when the work is not a
    live dispense, or the payer has no price for the medicine on that day (the claim then uses the clinic's price)."""
    row = db.execute("""SELECT d.qty, i.drug_id FROM dispenses d JOIN prescription_items i ON i.id = d.prescription_item_id
                        WHERE d.procedure_id = ? AND d.clinic_id = ? AND d.status = 'dispensed'""", (procedure_id, cid)).fetchone()
    if not row or row["drug_id"] is None:
        return None
    price = payer_price_on(db, cid, payer_id, row["drug_id"], day)
    return None if price is None else row["qty"] * price
