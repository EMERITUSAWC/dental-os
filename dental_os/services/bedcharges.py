"""Bed charges (version 0.82). A ward has a daily rate. When a person has left a bed, the stay can be charged: it becomes finished work
("Bed day") on the person's account, so their balance, invoices and statements all see it, and it is recorded against the stay so the same
stay is not charged twice.

How the days are counted: the nights spent in the bed, that is the midnights between going in and leaving, and never fewer than one. Someone in
at 10:00 and out at 09:00 the next morning is one day. The rate and the days are copied onto the charge, so changing a ward's rate later never
changes a charge already made. A stay has one live charge at a time: if the work is voided (here or on the treatment screen) the stay can be charged
again. The money goes through the ordinary account, so a closed accounting period refuses a charge dated inside it.

Dated rates (0.132). A ward can have a rate that starts on a day. A stay is charged with the rate in force on the day it ended (the whole
stay at that one rate, not split at the change), so a stay from before a rise is still charged the old rate when it is charged late. A ward
with no dated rate keeps its single rate. Charges already made never change.
Rates for one bed (0.196). A bed can have its own daily rate from a day, for a private room or a bed with a monitor. A stay is charged with the
bed's rate in force on the day it ended; before the bed's first day, or for a bed with none, the ward's rate is used. A bed that has its own
rate does not follow a later change to the ward's rate: its own latest rate stays until a manager gives it another or removes it. A zero rate
on a bed means the stay cannot be charged, as it does for a ward. Charges already made never change.
Splitting at a rate change (0.224). A clinic can choose to charge a stay night by night instead: each night is charged at the rate in
force on the evening it began (the bed's own, else the ward's), so a stay over a price change pays the old price for the nights before it
and the new price after. A stay of no night is charged one day at the rate of the day it ended, as before. It is off until a manager turns
it on, so the rule above stays the default. A split charge is still one piece of work on the account; it is kept as one line for each rate,
all pointing to that work, so voiding it voids the whole charge.
Audit entries say what happened and never carry words typed by anyone."""
import datetime
import re

from . import audit, money, periodlock, treatment
from .billing import _begin
from .wards import WardError, _bed, _ward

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


# ------------------------------------------------------------------------------------------------------------ dated rates (0.132)
FIRST_DAY, LAST_DAY = "2000-01-01", "2100-12-31"


def rate_on(db, cid, wid, day):
    """A ward's daily rate on a day: the latest rate that started on or before it, else the ward's own rate. None when there is none."""
    dated = db.execute("""SELECT daily_rate_p FROM ward_rate_changes WHERE clinic_id = ? AND ward_id = ? AND effective_from <= ?
                          ORDER BY effective_from DESC LIMIT 1""", (cid, wid, str(day)[:10])).fetchone()
    return dated[0] if dated else rate(db, cid, wid)


def rate_changes(db, cid, wid=None):
    """The dated rates, oldest first: one ward's, or every ward's with its name."""
    sql = """SELECT r.id, r.ward_id, r.effective_from, r.daily_rate_p, w.name AS ward FROM ward_rate_changes r JOIN wards w ON w.id = r.ward_id
             WHERE r.clinic_id = ?"""
    args = [cid]
    if wid is not None:
        sql += " AND r.ward_id = ?"
        args.append(wid)
    return db.execute(sql + " ORDER BY w.name, r.effective_from", args).fetchall()


def _day(value):
    text = value.strip() if isinstance(value, str) else ""
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            raise ValueError
        datetime.date.fromisoformat(text)
    except ValueError:
        raise BedChargeError("Give the day the rate starts, as year-month-day, for example 2026-08-01.")
    if not FIRST_DAY <= text <= LAST_DAY:
        raise BedChargeError("Give the day the rate starts, between 2000 and 2100.")
    return text


def schedule_rate(db, clinic, user_id, wid, text, effective_from):
    """Give a ward a daily rate that starts on a day. The same day again changes that rate. Charges already made never change."""
    cid = clinic["id"]
    _begin(db)
    _ward(db, clinic, wid)
    day = _day(effective_from)
    try:
        amount = money.parse_money(text, clinic["currency"], allow_zero=True)
    except ValueError as exc:
        raise BedChargeError(str(exc))
    row = db.execute("SELECT id FROM ward_rate_changes WHERE ward_id = ? AND effective_from = ?", (wid, day)).fetchone()
    if row:
        db.execute("UPDATE ward_rate_changes SET daily_rate_p = ?, created_by = ? WHERE id = ?", (amount, user_id, row["id"]))
        change_id, outcome = row["id"], "changed"
    else:
        change_id, outcome = db.execute("INSERT INTO ward_rate_changes(clinic_id, ward_id, effective_from, daily_rate_p, created_by) VALUES (?,?,?,?,?)",
                                        (cid, wid, day, amount, user_id)).lastrowid, "new"
    audit.log(db, cid, user_id, "ward.rate_change", "ward", wid, outcome)
    return change_id


def remove_rate_change(db, clinic, user_id, change_id):
    cid = clinic["id"]
    _begin(db)
    row = db.execute("SELECT id, ward_id FROM ward_rate_changes WHERE id = ? AND clinic_id = ?",
                     (change_id if isinstance(change_id, int) else -1, cid)).fetchone()
    if not row:
        raise BedChargeError("That rate was not found.")
    db.execute("DELETE FROM ward_rate_changes WHERE id = ?", (row["id"],))
    audit.log(db, cid, user_id, "ward.rate_change_remove", "ward", row["ward_id"])


# ------------------------------------------------------------------------------------------------------------ rates for one bed (0.196)
def bed_rate_on(db, cid, bid, day):
    """One bed's own daily rate on a day: the latest that started on or before it. None when the bed has none yet (the ward's rate applies)."""
    row = db.execute("""SELECT daily_rate_p FROM bed_rate_changes WHERE clinic_id = ? AND bed_id = ? AND effective_from <= ?
                        ORDER BY effective_from DESC LIMIT 1""", (cid, bid, str(day)[:10])).fetchone()
    return row[0] if row else None


def stay_rate(db, cid, bed_id, ward_id, day):
    """The daily rate a stay in this bed is charged at, by the day it ended: the bed's own, else the ward's."""
    own = bed_rate_on(db, cid, bed_id, day)
    return own if own is not None else rate_on(db, cid, ward_id, day)


def bed_rate_changes(db, cid, bid=None):
    """The beds' own rates, grouped by ward and bed, oldest first: one bed's, or every bed's with its ward and label."""
    sql = """SELECT r.id, r.bed_id, r.effective_from, r.daily_rate_p, b.label AS bed, w.name AS ward FROM bed_rate_changes r
             JOIN beds b ON b.id = r.bed_id JOIN wards w ON w.id = b.ward_id WHERE r.clinic_id = ?"""
    args = [cid]
    if bid is not None:
        sql += " AND r.bed_id = ?"
        args.append(bid)
    return db.execute(sql + " ORDER BY w.name, b.label, r.effective_from", args).fetchall()


def schedule_bed_rate(db, clinic, user_id, bid, text, effective_from):
    """Give a bed its own daily rate from a day. The same day again changes that rate. Charges already made never change."""
    cid = clinic["id"]
    _begin(db)
    _bed(db, clinic, bid)
    day = _day(effective_from)
    try:
        amount = money.parse_money(text, clinic["currency"], allow_zero=True)
    except ValueError as exc:
        raise BedChargeError(str(exc))
    row = db.execute("SELECT id FROM bed_rate_changes WHERE bed_id = ? AND effective_from = ?", (bid, day)).fetchone()
    if row:
        db.execute("UPDATE bed_rate_changes SET daily_rate_p = ?, created_by = ? WHERE id = ?", (amount, user_id, row["id"]))
        change_id, outcome = row["id"], "changed"
    else:
        change_id, outcome = db.execute("INSERT INTO bed_rate_changes(clinic_id, bed_id, effective_from, daily_rate_p, created_by) VALUES (?,?,?,?,?)",
                                        (cid, bid, day, amount, user_id)).lastrowid, "new"
    audit.log(db, cid, user_id, "bed.rate_change", "bed", bid, outcome)
    return change_id


def remove_bed_rate_change(db, clinic, user_id, change_id):
    cid = clinic["id"]
    _begin(db)
    row = db.execute("SELECT id, bed_id FROM bed_rate_changes WHERE id = ? AND clinic_id = ?",
                     (change_id if isinstance(change_id, int) else -1, cid)).fetchone()
    if not row:
        raise BedChargeError("That rate was not found.")
    db.execute("DELETE FROM bed_rate_changes WHERE id = ?", (row["id"],))
    audit.log(db, cid, user_id, "bed.rate_change_remove", "bed", row["bed_id"])


def split_on(db, cid):
    row = db.execute("SELECT split_at_change FROM bed_charge_settings WHERE clinic_id = ?", (cid,)).fetchone()
    return bool(row and row["split_at_change"])


def set_split(db, clinic, user, on):
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise BedChargeError("Only a manager can change how bed stays are charged.")
    if not isinstance(on, bool):
        raise BedChargeError("Choose how a stay over a rate change is charged.")
    if db.execute("SELECT 1 FROM bed_charge_settings WHERE clinic_id = ?", (cid,)).fetchone():
        db.execute("UPDATE bed_charge_settings SET split_at_change = ?, updated_by = ?, updated_at = datetime('now') WHERE clinic_id = ?",
                   (int(on), user["id"], cid))
    else:
        db.execute("INSERT INTO bed_charge_settings(clinic_id, split_at_change, updated_by) VALUES (?,?,?)", (cid, int(on), user["id"]))
    audit.log(db, cid, user["id"], "bed.charge_rule", "clinic", cid, "split" if on else "whole")


def parts(db, cid, bed_id, ward_id, started_at, ended_at):
    """How a stay is charged: a list of (days, daily rate), one for each run of nights at the same rate. A rate is None when there is none
    to charge by. Without the split, one part: every day at the rate on the day the stay ended."""
    if not split_on(db, cid):
        return [(bed_days(started_at, ended_at), stay_rate(db, cid, bed_id, ward_id, ended_at[:10]))]
    first, last = datetime.date.fromisoformat(started_at[:10]), datetime.date.fromisoformat(ended_at[:10])
    if last <= first:
        return [(1, stay_rate(db, cid, bed_id, ward_id, ended_at[:10]))]
    out = []
    day = first
    while day < last:
        r = stay_rate(db, cid, bed_id, ward_id, day.isoformat())
        if out and out[-1][1] == r:
            out[-1] = (out[-1][0] + 1, r)
        else:
            out.append((1, r))
        day += datetime.timedelta(days=1)
    return out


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
    bands = parts(db, cid, stay["bed_id"], stay["ward_id"], stay["started_at"], stay["ended_at"])
    if not all(rate_p for _days, rate_p in bands):
        raise BedChargeError("This ward has no daily rate. Ask a manager to set one first.")
    if _live(db, cid, stay["id"]):
        raise BedChargeError("That stay is already charged.")
    done_on = stay["ended_at"][:10]
    periodlock.check(db, clinic, done_on, BedChargeError)
    days = sum(d for d, _r in bands)
    amount = sum(d * r for d, r in bands)
    pid = db.execute(
        """INSERT INTO procedures(clinic_id, patient_id, code_id, status, fee_p, planned_on, done_on, created_by)
           VALUES (?,?,?,'done',?,?,?,?)""", (cid, stay["patient_id"], _code(db, cid), amount, done_on, done_on, user_id)).lastrowid
    for d, r in bands:                                                                                    # 0.224: one line for each rate
        db.execute("""INSERT INTO bed_stay_charges(clinic_id, bed_stay_id, procedure_id, days, rate_p, amount_p, created_by)
                      VALUES (?,?,?,?,?,?,?)""", (cid, stay["id"], pid, d, r, d * r, user_id))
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
        """SELECT s.id AS stay_id, s.started_at, s.ended_at, b.id AS bed_id, b.label AS bed, w.id AS ward_id, w.name AS ward
           FROM bed_stays s JOIN visits v ON v.id = s.visit_id JOIN beds b ON b.id = s.bed_id JOIN wards w ON w.id = b.ward_id
           WHERE s.clinic_id = ? AND v.patient_id = ? AND s.ended_at IS NOT NULL AND NOT EXISTS (
             SELECT 1 FROM bed_stay_charges c JOIN procedures p ON p.id = c.procedure_id
             WHERE c.bed_stay_id = s.id AND p.status = 'done')
           ORDER BY s.started_at, s.id""", (cid, patient_id)).fetchall()
    out = []
    for r in rows:
        bands = parts(db, cid, r["bed_id"], r["ward_id"], r["started_at"], r["ended_at"])
        days = sum(d for d, _r in bands)
        ok = all(rate_p for _d, rate_p in bands)
        out.append({"stay_id": r["stay_id"], "ward_id": r["ward_id"], "ward": r["ward"], "bed": r["bed"], "started_at": r["started_at"],
                    "ended_at": r["ended_at"], "days": days, "rate_p": bands[0][1] if ok and len(bands) == 1 else None,
                    "amount_p": sum(d * rate_p for d, rate_p in bands) if ok else None,
                    "parts": [{"days": d, "rate_p": rate_p} for d, rate_p in bands] if ok and len(bands) > 1 else []})
    return out


def charges(db, clinic, patient_id):
    """Every bed charge made for the person, newest first. live is 1 while the work is still on their account."""
    return db.execute(
        """SELECT c.*, CASE WHEN p.status = 'done' THEN 1 ELSE 0 END AS live, w.name AS ward, b.label AS bed, s.started_at, s.ended_at
           FROM bed_stay_charges c JOIN procedures p ON p.id = c.procedure_id JOIN bed_stays s ON s.id = c.bed_stay_id
           JOIN beds b ON b.id = s.bed_id JOIN wards w ON w.id = b.ward_id
           WHERE c.clinic_id = ? AND p.patient_id = ? ORDER BY c.id DESC""", (clinic["id"], patient_id)).fetchall()
