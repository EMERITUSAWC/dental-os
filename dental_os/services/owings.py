"""Part supply and owings (version 0.179).

When the pharmacy has less of a medicine than the person needs, it hands over what it has and owes the rest. Here a clinician dispenses part
of an item and records how many are owed. The owing stays open on the pharmacy page until the rest is handed over, the person no longer needs
it, or it runs out of time.

The rest is handed over as the same dispense: stock comes out of the soonest-expiring batches in date, the batches are kept on the owing,
and the charge for the rest goes on the account at the unit price the first part was charged at. The medicines are checked again against the
person's allergies and medicines; a stop needs a dentist or a manager to write why. A controlled medicine needs a manager, as for any
dispense. Taking the dispense back returns all of it and voids both charges, and closes an open owing.

How long an owing can be supplied follows UK rules as a safe default: a controlled medicine within 28 days of the prescription date (Community
Pharmacy England: Schedule 2, 3 and 4 controlled drugs "must be dispensed within 28 days of the appropriate date"; the 28 days here count the
prescription day as day 1, the stricter reading), and any other prescription medicine within six months beginning with the prescription date
(Human Medicines Regulations 2012, regulation 217). Nothing is handed over for a person who has died. The audit trail carries numbers, never
the words typed."""
import datetime

from . import audit, deaths, periodlock, permissions, pharmacy as PH, stock
from .billing import _begin
from .timeutil import add_months, now_local, parse_date

CONTROLLED_DAYS = 28


class OwingError(Exception):
    pass


def _is_id(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _today(clinic, now):
    return (now or now_local(clinic["timezone"])).date()


def last_day(issued_on, controlled):
    """The last day the rest of a prescription can be handed over."""
    start = parse_date(issued_on) if isinstance(issued_on, str) else issued_on
    if controlled:
        return start + datetime.timedelta(days=CONTROLLED_DAYS - 1)
    return add_months(start, 6) - datetime.timedelta(days=1)


def get(db, cid, owing_id):
    if not _is_id(owing_id):
        return None
    return db.execute("""SELECT o.*, d.prescription_item_id, d.item_id AS stock_item_id, d.status AS dispense_status, d.qty AS dispensed_qty,
                                i.name, i.strength, i.form, i.controlled, i.drug_id, r.issued_on, r.status AS rx_status
                         FROM dispense_owings o JOIN dispenses d ON d.id = o.dispense_id JOIN prescription_items i ON i.id = d.prescription_item_id
                         JOIN prescriptions r ON r.id = i.prescription_id WHERE o.id = ? AND o.clinic_id = ?""", (owing_id, cid)).fetchone()


def for_dispense(db, cid, dispense_id):
    return db.execute("SELECT * FROM dispense_owings WHERE clinic_id = ? AND dispense_id = ?", (cid, dispense_id)).fetchone()


def part_dispense(db, clinic, user, item_id, qty, owed, reason=None, now=None):
    """Hand over part of an item and owe the rest. Returns (dispense id, owing id)."""
    if not isinstance(owed, int) or isinstance(owed, bool) or owed <= 0:
        raise OwingError("Enter how many are owed, as a whole number.")
    try:
        did = PH.dispense(db, clinic, user, item_id, qty, reason)
    except PH.PharmacyError as exc:
        raise OwingError(str(exc))
    d = PH.get_dispense(db, clinic["id"], did)
    oid = db.execute("""INSERT INTO dispense_owings(clinic_id, dispense_id, patient_id, owed_qty, unit_price_p, made_by)
                        VALUES (?,?,?,?,?,?)""", (clinic["id"], did, d["patient_id"], owed, d["unit_price_p"], user["id"])).lastrowid
    audit.log(db, clinic["id"], user["id"], "pharmacy.owe", "patient", d["patient_id"], f"{owed} units owed")
    return did, oid


def supply(db, clinic, user, owing_id, reason=None, now=None):
    """Hand over the rest of an owing, as part of the same dispense."""
    cid = clinic["id"]
    if not permissions.can_clinical(user):
        raise OwingError("Only clinical staff can hand over an owing.")
    o = get(db, cid, owing_id)
    if not o:
        raise OwingError("That owing was not found.")
    if o["status"] != "open":
        raise OwingError("That owing is already closed.")
    if o["dispense_status"] != "dispensed" or o["rx_status"] != "issued":
        raise OwingError("The dispense or the prescription behind this owing is no longer live.")
    if deaths.died(db, cid, o["patient_id"]):
        raise OwingError("This person has died. Nothing is handed over.")
    today = _today(clinic, now)
    if today > last_day(o["issued_on"], o["controlled"]):
        raise OwingError("The time to hand over the rest of this prescription has passed. The person needs a new prescription.")
    if o["controlled"] and user["role"] != "manager":
        raise OwingError("Only a manager can dispense a controlled medicine.")
    item = PH.get_item(db, cid, o["prescription_item_id"])
    stops = sum(1 for w in PH.item_checks(db, cid, item) if w["level"] == "stop")
    kept = None
    if stops:
        if not permissions.can_sign(user):
            raise OwingError(PH.STOP_ASK)
        kept = reason.strip()[:PH.REASON_MAX] if isinstance(reason, str) else ""
        if len(kept) < PH.REASON_MIN:
            raise OwingError(PH.STOP_REASON)
    amount = o["owed_qty"] * o["unit_price_p"]
    day = today.isoformat()
    _begin(db)
    if amount:
        periodlock.check(db, clinic, day, OwingError)
    try:
        taken = stock.take(db, clinic, user["id"], o["stock_item_id"], o["owed_qty"], note="Owing handed over")
    except (stock.StockError, LookupError) as exc:
        raise OwingError(str(exc) if isinstance(exc, stock.StockError) else "Pick a stock item.")
    proc_id = None
    if amount:
        proc_id = db.execute("""INSERT INTO procedures(clinic_id, patient_id, code_id, status, fee_p, planned_on, done_on, created_by)
                                VALUES (?,?,?,'done',?,?,?,?)""", (cid, o["patient_id"], PH._code(db, cid), amount, day, day, user["id"])).lastrowid
    for use_id, batch, n in taken:
        db.execute("""INSERT INTO owing_batches(clinic_id, owing_id, batch_move_id, use_move_id, qty, batch_no, expires_on) VALUES (?,?,?,?,?,?,?)""",
                   (cid, o["id"], batch["id"], use_id, n, batch["batch_no"], batch["expires_on"]))
    db.execute("UPDATE dispenses SET qty = qty + ?, amount_p = amount_p + ? WHERE id = ? AND clinic_id = ?",
               (o["owed_qty"], amount, o["dispense_id"], cid))
    db.execute("""UPDATE dispense_owings SET status = 'supplied', procedure_id = ?, closed_by = ?, closed_at = datetime('now'), safety_stops = ?,
                  safety_reason = ? WHERE id = ?""", (proc_id, user["id"], stops, kept, o["id"]))
    audit.log(db, cid, user["id"], "pharmacy.owing_supplied", "patient", o["patient_id"], f"{o['owed_qty']} units"
              + (", safety warning overridden" if stops else ""))


def cancel(db, clinic, user, owing_id, reason):
    """Close an owing that is no longer needed (the person got it elsewhere, or the prescriber stopped it)."""
    cid = clinic["id"]
    if not permissions.can_clinical(user):
        raise OwingError("Only clinical staff can close an owing.")
    o = get(db, cid, owing_id)
    if not o:
        raise OwingError("That owing was not found.")
    if o["status"] != "open":
        raise OwingError("That owing is already closed.")
    reason = " ".join(str(reason or "").split())[:200]
    if not reason:
        raise OwingError("Say why the rest is not needed.")
    db.execute("UPDATE dispense_owings SET status = 'cancelled', closed_by = ?, closed_at = datetime('now'), close_reason = ? WHERE id = ?",
               (user["id"], reason, o["id"]))
    audit.log(db, cid, user["id"], "pharmacy.owing_closed", "patient", o["patient_id"], f"{o['owed_qty']} units")


def on_return(db, clinic, user, dispense_id, reason):
    """Called when a dispense is taken back: the charge for the rest is voided and an open owing is closed."""
    from . import treatment
    cid = clinic["id"]
    o = for_dispense(db, cid, dispense_id)
    if not o:
        return
    if o["status"] == "supplied":
        d = PH.get_dispense(db, cid, dispense_id)
        try:
            for p in db.execute("SELECT batch_move_id, qty FROM owing_batches WHERE clinic_id = ? AND owing_id = ? ORDER BY id", (cid, o["id"])).fetchall():
                stock.move(db, clinic, user["id"], d["item_id"], "adjust", p["qty"], note="Taken back from a dispense", from_move_id=p["batch_move_id"])
        except (stock.StockError, LookupError) as exc:
            raise PH.PharmacyError(str(exc) if isinstance(exc, stock.StockError) else "Pick a stock item.")
    if o["status"] == "supplied" and o["procedure_id"]:
        work = db.execute("SELECT status FROM procedures WHERE id = ? AND clinic_id = ?", (o["procedure_id"], cid)).fetchone()
        if work and work["status"] == "done":
            try:
                treatment.void(db, cid, user["id"], o["procedure_id"], reason)
            except treatment.TreatmentError as exc:
                raise PH.PharmacyError(str(exc))
    if o["status"] == "open":
        db.execute("""UPDATE dispense_owings SET status = 'cancelled', closed_by = ?, closed_at = datetime('now'),
                      close_reason = 'The dispense was taken back.' WHERE id = ?""", (user["id"], o["id"]))


def open_list(db, clinic, now=None):
    """Open owings, the soonest last day first, with the days left and whether stock is in date to hand them over."""
    today = _today(clinic, now)
    rows = db.execute("""SELECT o.*, d.item_id AS stock_item_id, d.prescription_item_id, i.name, i.strength, i.form, i.controlled, r.issued_on, p.first_name, p.last_name
                         FROM dispense_owings o JOIN dispenses d ON d.id = o.dispense_id JOIN prescription_items i ON i.id = d.prescription_item_id
                         JOIN prescriptions r ON r.id = i.prescription_id JOIN patients p ON p.id = o.patient_id AND p.clinic_id = o.clinic_id
                         WHERE o.clinic_id = ? AND o.status = 'open' ORDER BY o.id""", (clinic["id"],)).fetchall()
    out = []
    for r in rows:
        last = last_day(r["issued_on"], r["controlled"])
        have = sum(b["qty"] for b in stock.usable(db, clinic, r["stock_item_id"]))
        stop = any(w["level"] == "stop" for w in PH.item_checks(db, clinic["id"], PH.get_item(db, clinic["id"], r["prescription_item_id"])))
        out.append({"o": r, "last_day": last, "days_left": (last - today).days, "expired": today > last, "in_date": have,
                    "enough": have >= r["owed_qty"], "stop": stop})
    out.sort(key=lambda x: (x["last_day"], x["o"]["id"]))
    return out
