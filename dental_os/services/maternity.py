"""Antenatal care (version 0.115). A clinician books a pregnancy for a woman: the first day of her last period (LMP) or a date of delivery from a scan,
how many times she has been pregnant (gravida) and how many births she has had (para), and a short note on risks. The expected date of delivery (EDD)
is the LMP plus 280 days (Naegele's rule) unless a scan gave it. Each antenatal contact records the date and the readings: blood pressure (always),
and when taken weight, fundal height, the baby's heart rate and protein in the urine. The gestation at each contact is worked out from the EDD.

The schedule is the World Health Organization's 2016 model of eight contacts: by 12 weeks, then at 20, 26, 30, 34, 36, 38 and 40 weeks, and a
return for delivery at 41 weeks if the baby has not come. Each contact has a window: up to 12 weeks for the first, and after the previous contact's
week up to its own week for the others. A window is missed when it has closed with no contact in it. Blood pressure of 140 over 90 or more, and
protein of 1+ or more, are marked for the clinician to look at. This is a record and a prompt: what to do is the clinician's decision.
Audit entries say what happened (a source, an outcome or a reason), never the readings, the dates or the words typed."""
import re
from datetime import date, timedelta
from decimal import Decimal

from . import audit, patients as P, permissions
from .timeutil import now_local

TERM_DAYS = 280
CONTACT_WEEKS = (12, 20, 26, 30, 34, 36, 38, 40)
DELIVERY_WEEKS = 41
OUTCOMES = {"live_birth": "Live birth", "stillbirth": "Stillbirth", "miscarriage": "Miscarriage", "termination": "Termination",
            "ectopic": "Ectopic pregnancy", "other": "Other"}
PROTEIN = {"negative": "Negative", "trace": "Trace", "plus1": "1+", "plus2": "2+", "plus3": "3+"}
PROTEIN_FLAG = ("plus1", "plus2", "plus3")
STRIKE_REASONS = {"wrong_person": "Wrong person", "wrong_value": "Wrong value", "duplicate": "Duplicate", "other": "Other"}
BP_FLAG = (140, 90)
MAX_NOTE = 500
DATE_HELP = "Give the date as 2026-12-31."


class MaternityError(Exception):
    pass


def _today(clinic, now):
    return (now or now_local(clinic["timezone"])).date()


def _is_id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _whole(value, low, high):
    return _is_id(value) and low <= value <= high


def _date(text):
    try:
        day = date.fromisoformat(text) if isinstance(text, str) else None
    except ValueError:
        day = None
    if day is None or day.isoformat() != text:
        raise MaternityError(DATE_HELP)
    return day


NOTE_LONG = {300: "Keep the note to 300 characters or fewer.", 500: "Keep the note to 500 characters or fewer."}


def _note(value, limit=MAX_NOTE):
    value = value.strip() if isinstance(value, str) else ""
    if len(value) > limit:
        raise MaternityError(NOTE_LONG[limit])
    return value


def gestation(edd, on):
    """Days of pregnancy on a day, from the expected date of delivery (which is day 280)."""
    return TERM_DAYS - (date.fromisoformat(edd) - on).days


def weeks_days(days):
    return {"weeks": days // 7, "days": days % 7, "text": f"{days // 7}+{days % 7}"}


def edd_from_lmp(lmp):
    return lmp + timedelta(days=TERM_DAYS)


def _woman(db, clinic, pid):
    person = P.get(db, clinic["id"], pid) if _is_id(pid) else None
    if not person:
        raise MaternityError("That person was not found.")
    if person["anonymised_on"]:
        raise MaternityError("That person has been anonymised.")
    if person["gender"] == "Male":
        raise MaternityError("This record is marked as male. Correct the record first if that is wrong.")
    return person


def current(db, cid, pid):
    return db.execute("SELECT * FROM pregnancies WHERE clinic_id = ? AND patient_id = ? AND status = 'ongoing' ORDER BY id DESC LIMIT 1", (cid, pid)).fetchone()


def get(db, cid, pregnancy_id):
    if not _is_id(pregnancy_id):
        return None
    return db.execute("SELECT * FROM pregnancies WHERE id = ? AND clinic_id = ?", (pregnancy_id, cid)).fetchone()


# ----------------------------------------------------------------------------------------------------------------------------- booking and ending
def book(db, clinic, user, pid, gravida, para, lmp=None, scan_edd=None, risk_note="", now=None):
    """Book a pregnancy. Give the LMP, or a date of delivery from a scan (which wins when both are given). Returns its id."""
    cid, today = clinic["id"], _today(clinic, now)
    _woman(db, clinic, pid)
    if current(db, cid, pid):
        raise MaternityError("This person already has a pregnancy that is going on. End it first.")
    if not _whole(gravida, 1, 30):
        raise MaternityError("Give the number of pregnancies, this one included, as a whole number from 1 to 30.")
    if not _is_id(para) or not 0 <= para < gravida:
        raise MaternityError("Give the number of births as a whole number below the number of pregnancies.")
    lmp_day = _date(lmp) if lmp not in (None, "") else None
    if lmp_day is not None and lmp_day > today:
        raise MaternityError("The last period cannot start in the future.")
    if scan_edd not in (None, ""):
        edd, source = _date(scan_edd), "scan"
    elif lmp_day is not None:
        edd, source = edd_from_lmp(lmp_day), "lmp"
    else:
        raise MaternityError("Give the first day of the last period, or the date of delivery from a scan.")
    days = TERM_DAYS - (edd - today).days
    if not 0 <= days <= DELIVERY_WEEKS * 7 + 7:
        raise MaternityError("That date gives a pregnancy of more than 42 weeks or one that has not started. Check the dates.")
    note = _note(risk_note, 300)
    preg = db.execute("""INSERT INTO pregnancies(clinic_id, patient_id, lmp, edd, edd_source, gravida, para, risk_note, booked_on, booked_by)
                         VALUES (?,?,?,?,?,?,?,?,?,?)""", (cid, pid, lmp_day.isoformat() if lmp_day else None, edd.isoformat(), source, gravida, para, note,
                                                          today.isoformat(), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "maternity.book", "pregnancy", preg, source)
    return preg


def end(db, clinic, user, pregnancy_id, outcome, ended_on=None, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    row = get(db, cid, pregnancy_id)
    if not row:
        raise MaternityError("That pregnancy was not found.")
    if row["status"] != "ongoing":
        raise MaternityError("That pregnancy has already ended.")
    if not isinstance(outcome, str) or outcome not in OUTCOMES:
        raise MaternityError("Pick the outcome, from the list.")
    day = today if ended_on in (None, "") else _date(ended_on)
    if day > today:
        raise MaternityError("The date cannot be in the future.")
    start = date.fromisoformat(row["lmp"]) if row["lmp"] else date.fromisoformat(row["edd"]) - timedelta(days=TERM_DAYS)
    if day < start:
        raise MaternityError("The date cannot be before the pregnancy started.")
    n = db.execute("UPDATE pregnancies SET status = 'ended', outcome = ?, ended_on = ?, ended_by = ? WHERE id = ? AND clinic_id = ? AND status = 'ongoing'",
                   (outcome, day.isoformat(), user["id"], pregnancy_id, cid)).rowcount
    if n != 1:
        raise MaternityError("That pregnancy has just changed. Look at it again.")
    audit.log(db, cid, user["id"], "maternity.end", "pregnancy", pregnancy_id, outcome)


# ----------------------------------------------------------------------------------------------------------------------------- contacts
def _weight(value):
    """A weight typed as 64.5 (kg) as tenths of a kilogram, or None when nothing was typed. Anything else is refused."""
    if value in (None, ""):
        return None
    text = value.strip() if isinstance(value, str) else (repr(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else "")
    if not re.fullmatch(r"[0-9]{2,3}(\.[0-9])?", text):
        raise MaternityError("Give the weight in kilograms with at most one decimal, from 30.0 to 250.0.")
    tenths = int(Decimal(text) * 10)
    if not 300 <= tenths <= 2500:
        raise MaternityError("Give the weight in kilograms with at most one decimal, from 30.0 to 250.0.")
    return tenths


def record_contact(db, clinic, user, pid, systolic, diastolic, seen_on=None, weight=None, fundal_cm=None, fetal_heart=None, protein="", note="", now=None):
    """Record one antenatal contact for the pregnancy that is going on. Returns its id."""
    cid, today = clinic["id"], _today(clinic, now)
    _woman(db, clinic, pid)
    preg = current(db, cid, pid)
    if not preg:
        raise MaternityError("This person has no pregnancy that is going on. Book it first.")
    day = today if seen_on in (None, "") else _date(seen_on)
    if day > today:
        raise MaternityError("The date cannot be in the future.")
    days = gestation(preg["edd"], day)
    if days < 0:
        raise MaternityError("The date cannot be before the pregnancy started.")
    if days > 315:
        raise MaternityError("That date is more than 45 weeks into the pregnancy. Check the dates.")
    if not _whole(systolic, 50, 260):
        raise MaternityError("Give the top blood pressure as a whole number from 50 to 260.")
    if not (_whole(diastolic, 30, 180) and diastolic < systolic):
        raise MaternityError("Give the lower blood pressure as a whole number from 30 to 180, below the top number.")
    tenths = _weight(weight)
    if fundal_cm is not None and not _whole(fundal_cm, 10, 50):
        raise MaternityError("Give the fundal height as a whole number of centimetres from 10 to 50.")
    if fetal_heart is not None and not _whole(fetal_heart, 60, 220):
        raise MaternityError("Give the baby's heart rate as a whole number from 60 to 220 beats a minute.")
    if protein not in ("", None) and protein not in PROTEIN:
        raise MaternityError("Pick the urine protein, from the list.")
    text = _note(note)
    kid = db.execute("""INSERT INTO anc_contacts(clinic_id, patient_id, pregnancy_id, seen_on, gestation_days, systolic, diastolic, weight_tenths, fundal_cm,
                        fetal_heart, urine_protein, note, recorded_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, pid, preg["id"], day.isoformat(), days, systolic, diastolic, tenths, fundal_cm, fetal_heart, protein or "", text, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "maternity.contact", "anc_contact", kid, "flag" if _flags_of(systolic, diastolic, protein or "") else "ok")
    return kid


def strike_contact(db, clinic, user, contact_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    row = db.execute("SELECT * FROM anc_contacts WHERE id = ? AND clinic_id = ?", (contact_id, cid)).fetchone() if _is_id(contact_id) else None
    if not row:
        raise MaternityError("That contact was not found.")
    if row["void_reason"]:
        raise MaternityError("That contact is already struck out.")
    if row["recorded_by"] != user["id"] and not permissions.can_sign(user):
        raise MaternityError("Only the person who recorded it, a dentist or a manager can strike it out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise MaternityError("Pick why it is struck out, from the list.")
    n = db.execute("UPDATE anc_contacts SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ? AND void_reason = ''",
                   (reason, today.isoformat(), user["id"], contact_id, cid)).rowcount
    if n != 1:
        raise MaternityError("That contact has just changed. Look at it again.")
    audit.log(db, cid, user["id"], "maternity.strike", "anc_contact", contact_id, reason)


# ----------------------------------------------------------------------------------------------------------------------------- what to show
def _flags_of(systolic, diastolic, protein):
    flags = []
    if systolic >= BP_FLAG[0] or diastolic >= BP_FLAG[1]:
        flags.append("bp")
    if protein in PROTEIN_FLAG:
        flags.append("protein")
    return flags


def schedule(preg, contacts, today):
    """The eight contacts with their windows: the week, the day the week is reached, whether a contact fell in the window, and whether the window
    has closed with none (missed). Struck-out contacts do not count."""
    edd = date.fromisoformat(preg["edd"])
    start = edd - timedelta(days=TERM_DAYS)
    kept = [c["gestation_days"] for c in contacts if not c["void_reason"]]
    rows, low = [], -1
    for n, week in enumerate(CONTACT_WEEKS, 1):
        high = week * 7 + 6                                     # the window runs to the end of the contact's week
        due_on = start + timedelta(days=week * 7)
        met = any(low < d <= high for d in kept)
        closed = (today - start).days > high
        rows.append({"n": n, "week": week, "due_on": due_on.isoformat(), "met": met, "missed": closed and not met})
        low = high
    nxt = next((r for r in rows if not r["met"] and not r["missed"]), None)
    return {"rows": rows, "next": nxt, "missed": sum(r["missed"] for r in rows), "met": sum(r["met"] for r in rows),
            "delivery_on": (start + timedelta(days=DELIVERY_WEEKS * 7)).isoformat()}


def _contact(row):
    r = dict(row)
    r["struck"] = bool(r["void_reason"])
    r["gestation"] = weeks_days(r["gestation_days"])
    r["weight_kg"] = f"{r['weight_tenths'] // 10}.{r['weight_tenths'] % 10}" if r["weight_tenths"] is not None else None
    r["flags"] = _flags_of(r["systolic"], r["diastolic"], r["urine_protein"])
    return r


def _summary(db, cid, preg, today):
    contacts = [_contact(c) for c in db.execute("SELECT * FROM anc_contacts WHERE clinic_id = ? AND pregnancy_id = ? ORDER BY seen_on DESC, id DESC",
                                                (cid, preg["id"])).fetchall()]
    days = gestation(preg["edd"], today) if preg["status"] == "ongoing" else None
    kept = [c for c in contacts if not c["struck"]]
    return {**dict(preg), "gestation": weeks_days(days) if days is not None and days >= 0 else None, "contacts": contacts,
            "schedule": schedule(preg, contacts, today), "latest": kept[0] if kept else None,
            "past_delivery_week": days is not None and days >= DELIVERY_WEEKS * 7}


def for_patient(db, clinic, pid, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    pregs = db.execute("SELECT * FROM pregnancies WHERE clinic_id = ? AND patient_id = ? ORDER BY booked_on DESC, id DESC", (cid, pid)).fetchall()
    out = [_summary(db, cid, p, today) for p in pregs]
    return {"current": next((p for p in out if p["status"] == "ongoing"), None), "past": [p for p in out if p["status"] != "ongoing"]}


def board(db, clinic, now=None):
    """Every pregnancy going on, soonest delivery first, with the gestation, contacts met and missed, the next contact and any mark on the latest."""
    cid, today = clinic["id"], _today(clinic, now)
    rows = []
    for p in db.execute("""SELECT g.*, p.first_name, p.last_name FROM pregnancies g JOIN patients p ON p.id = g.patient_id AND p.clinic_id = g.clinic_id
                           WHERE g.clinic_id = ? AND g.status = 'ongoing' ORDER BY g.edd, g.id""", (cid,)).fetchall():
        s = _summary(db, cid, p, today)
        s["name"] = f"{p['first_name']} {p['last_name']}"
        rows.append(s)
    return {"rows": rows, "missed": sum(1 for r in rows if r["schedule"]["missed"]), "flagged": sum(1 for r in rows if r["latest"] and r["latest"]["flags"]),
            "past_delivery": sum(1 for r in rows if r["past_delivery_week"]), "today": today.isoformat()}
