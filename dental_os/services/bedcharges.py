"""Bed charges (version 0.82). A ward has a daily rate. When a person has left a bed, the stay can be charged: it becomes finished work
("Bed day") on the person's account, so their balance, invoices and statements all see it, and it is recorded against the stay so the same
stay is not charged twice.

How the days are counted: the nights spent in the bed, that is the midnights between going in and leaving, and never fewer than one. Someone in
at 10:00 and out at 09:00 the next morning is one day. The rate and the days are copied onto the charge, so changing a ward's rate later never
changes a charge already made. A stay has one live charge at a time: if the work is voided (here or on the treatment screen) the stay can be charged
again. The money goes through the ordinary account, so a closed accounting period refuses a charge dated inside it.
Audit entries say what happened and never carry words typed by anyone."""
import datetime

from . import audit, money, periodlock, treatment
from .billing import _begin
from .wards import WardError, _ward

CODE, CODE_NAME, CODE_CATEGORY = "BEDDAY", "Bed day", "Hospital"


class BedChargeError(WardError):
    pass


def rate(db, cid, wid):
    """The ward's daily rate in minor units, or None when none has been set."""
    row = db.execute("SELECT daily_rate_p FROM ward_rates WHERE clinic_id = ? AND ward_id = ?", (cid, wid)).fetchone()
    return row[0] if row else None


def set_rate(db, clinic, user_id, wid, text):
    _ward(db, clinic, wid)
    try:
        amount = money.parse_money(text, clinic["currency"], allow_zero=True)
    except ValueError as exc:
        raise BedChargeError(str(exc))
    db.execute("""INSERT INTO ward_rates(clinic_id, ward_id, daily_rate_p) VALUES (?,?,?)
                  ON CONFLICT(ward_id) DO UPDATE SET daily_rate_p = excluded.daily_rate_p, updated_at = datetime('now')""",
               (clinic["id"], wid, amount))
    audit.log(db, clinic["id"], user_id, "ward.rate", "ward", wid)


def bed_days(started_at, ended_at):
    """Nights between going in and leaving ('YYYY-MM-DD HH:MM' text), at least one."""
    nights = (datetime.date.fromisoformat(ended_at[:10]) - datetime.date.fromisoformat(started_at[:10])).days
    return max(1, nights)


def _stay(db, cid, stay_id):
    if not isinstance(stay_id, int):
        return None
    return db.execute(
        """SELECT s.*, b.ward_id, b.label AS bed_label, v.patient_id FROM bed_stays s JOIN beds b ON b.id = s.bed_id
           JOIN visits v ON v.id = s.visit_id WHERE s.id = ? AND s.clinic_id = ?""", (stay_id, cid)).fetchone()


def get_stay(db, cid, stay_id):
    return _stay(db, cid, stay_id)


def get_charge(db, cid, charge_id):
    if not isinstance(charge_id, int):
        return None
    return db.execute(
        """SELECT c.*, p.status AS work_status, p.patient_id, p.done_on FROM bed_stay_charges c JOIN procedures p ON p.id = c.procedure_id
           WHERE c.id = ? AND c.clinic_id = ?""", (charge_id, cid)).fetchone()


def _live(db, cid, stay_id):
    return db.execute(
        """SELECT c.id FROM bed_stay_charges c JOIN procedures p ON p.id = c.procedure_id
           WHERE c.clinic_id = ? AND c.bed_stay_id = ? AND p.status = 'done'""", (cid, stay_id)).fetchone()


def _code(db, cid):
    row = db.execute("SELECT id FROM procedure_codes WHERE clinic_id = ? AND code = ?", (cid, CODE)).fetchone()
    if row:
        return row[0]
    return db.execute("INSERT INTO procedure_codes(clinic_id, code, name, category, fee_p, active) VALUES (?,?,?,?,0,0)",
                      (cid, CODE, CODE_NAME, CODE_CATEGORY)).lastrowid


def charge(db, clinic, user_id, stay_id):
    """Charge a finished stay to the person's account. Returns the id of the work it created."""
    cid = clinic["id"]
    _begin(db)
    stay = _stay(db, cid, stay_id)
    if not stay:
        raise BedChargeError("That bed stay was not found.")
    if not stay["ended_at"]:
        raise BedChargeError("The person is still in the bed. Charge the stay once they have left it.")
    daily = rate(db, cid, stay["ward_id"])
    if not daily:
        raise BedChargeError("This ward has no daily rate. Ask a manager to set one first.")
    if _live(db, cid, stay["id"]):
        raise BedChargeError("That stay is already charged.")
    done_on = stay["ended_at"][:10]
    periodlock.check(db, clinic, done_on, BedChargeError)
    days = bed_days(stay["started_at"], stay["ended_at"])
    amount = days * daily
    pid = db.execute(
        """INSERT INTO procedures(clinic_id, patient_id, code_id, status, fee_p, planned_on, done_on, created_by)
           VALUES (?,?,?,'done',?,?,?,?)""", (cid, stay["patient_id"], _code(db, cid), amount, done_on, done_on, user_id)).lastrowid
    db.execute("""INSERT INTO bed_stay_charges(clinic_id, bed_stay_id, procedure_id, days, rate_p, amount_p, created_by)
                  VALUES (?,?,?,?,?,?,?)""", (cid, stay["id"], pid, days, daily, amount, user_id))
    audit.log(db, cid, user_id, "bed.charge", "bed_stay", stay["id"], f"{days} days")
    return pid


def void_charge(db, clinic, user_id, charge_id, reason):
    cid = clinic["id"]
    row = get_charge(db, cid, charge_id)
    if not row:
        raise BedChargeError("That charge was not found.")
    reason = (reason or "").strip() if isinstance(reason, str) or reason is None else ""
    if len(reason) < 3:
        raise BedChargeError("Say why the charge is being voided.")
    if row["work_status"] != "done":
        raise BedChargeError("That charge is already voided.")
    try:
        treatment.void(db, cid, user_id, row["procedure_id"], reason)
    except treatment.TreatmentError as exc:
        raise BedChargeError(str(exc))
    audit.log(db, cid, user_id, "bed.charge_void", "bed_stay", row["bed_stay_id"])


def unbilled(db, clinic, patient_id):
    """The person's finished stays with no live charge, oldest first. amount_p is None when the ward has no rate to charge by."""
    cid = clinic["id"]
    rows = db.execute(
        """SELECT s.id AS stay_id, s.started_at, s.ended_at, b.label AS bed, w.id AS ward_id, w.name AS ward, r.daily_rate_p
           FROM bed_stays s JOIN visits v ON v.id = s.visit_id JOIN beds b ON b.id = s.bed_id JOIN wards w ON w.id = b.ward_id
           LEFT JOIN ward_rates r ON r.ward_id = w.id
           WHERE s.clinic_id = ? AND v.patient_id = ? AND s.ended_at IS NOT NULL AND NOT EXISTS (
             SELECT 1 FROM bed_stay_charges c JOIN procedures p ON p.id = c.procedure_id
             WHERE c.bed_stay_id = s.id AND p.status = 'done')
           ORDER BY s.started_at, s.id""", (cid, patient_id)).fetchall()
    out = []
    for r in rows:
        days = bed_days(r["started_at"], r["ended_at"])
        daily = r["daily_rate_p"] or None
        out.append({"stay_id": r["stay_id"], "ward_id": r["ward_id"], "ward": r["ward"], "bed": r["bed"], "started_at": r["started_at"],
                    "ended_at": r["ended_at"], "days": days, "rate_p": daily, "amount_p": days * daily if daily else None})
    return out


def charges(db, clinic, patient_id):
    """Every bed charge made for the person, newest first. live is 1 while the work is still on their account."""
    return db.execute(
        """SELECT c.*, CASE WHEN p.status = 'done' THEN 1 ELSE 0 END AS live, w.name AS ward, b.label AS bed, s.started_at, s.ended_at
           FROM bed_stay_charges c JOIN procedures p ON p.id = c.procedure_id JOIN bed_stays s ON s.id = c.bed_stay_id
           JOIN beds b ON b.id = s.bed_id JOIN wards w ON w.id = b.ward_id
           WHERE c.clinic_id = ? AND p.patient_id = ? ORDER BY c.id DESC""", (clinic["id"], patient_id)).fetchall()
