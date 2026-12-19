"""Postnatal care (version 0.119). After a delivery recorded here (0.116), the mother's postnatal contacts are recorded and checked against the WHO
2022 schedule: a check in the first 24 hours (before leaving the facility), then between 48 and 72 hours, between 7 and 14 days, and in week six.

A contact records blood pressure, and when taken the temperature, whether bleeding is normal or heavy, how the baby is fed, and whether there is a
concern about mood; with a short note. Marks for a clinician: blood pressure 140/90 or more, a temperature of 38.0 C or more, heavy bleeding and a
mood concern. A window is met when a standing contact falls in it, missed once it has closed without one.
Audit entries say what happened, never a reading or a note."""
from datetime import date, timedelta

from . import audit, permissions
from .maternity import BP_FLAG, STRIKE_REASONS, MaternityError, _date, _is_id, _note, _today, _whole, _woman

# (key, label, first day after birth, last day after birth), days counted from the day of birth (day 0)
WINDOWS = (("first_day", "First 24 hours", 0, 1), ("days_2_3", "48 to 72 hours", 2, 3), ("days_7_14", "7 to 14 days", 7, 14),
           ("week_6", "Week six", 35, 41))
WINDOW_WORDS = {key: label for key, label, _first, _last in WINDOWS}
CARE_DAYS = 42
BLEEDING = {"normal": "Normal", "heavy": "Heavy"}
FEEDING = {"exclusive": "Breast milk only", "mixed": "Breast milk and formula", "formula": "Formula only", "none": "Not feeding"}
FEVER_TENTHS = 380


def _delivery(db, cid, pid):
    """The latest delivery recorded for this woman, or None."""
    return db.execute("SELECT * FROM deliveries WHERE clinic_id = ? AND patient_id = ? ORDER BY delivered_at DESC, id DESC LIMIT 1", (cid, pid)).fetchone()


def _temp(value):
    """A temperature typed as 37.4 (C) as tenths, or None when nothing was typed."""
    if value in (None, ""):
        return None
    text = value.strip() if isinstance(value, str) else ""
    parts = text.split(".")
    if not (len(parts) == 2 and len(parts[0]) == 2 and parts[0].isdigit() and len(parts[1]) == 1 and parts[1].isdigit()) and not (len(parts) == 1 and len(text) == 2 and text.isdigit()):
        raise MaternityError("Give the temperature in degrees with one decimal, from 34.0 to 43.0.")
    tenths = int(parts[0]) * 10 + (int(parts[1]) if len(parts) == 2 else 0)
    if not 340 <= tenths <= 430:
        raise MaternityError("Give the temperature in degrees with one decimal, from 34.0 to 43.0.")
    return tenths


def flags_of(systolic, diastolic, temp_tenths, bleeding, mood_concern):
    flags = []
    if systolic >= BP_FLAG[0] or diastolic >= BP_FLAG[1]:
        flags.append("bp")
    if temp_tenths is not None and temp_tenths >= FEVER_TENTHS:
        flags.append("fever")
    if bleeding == "heavy":
        flags.append("bleeding")
    if mood_concern:
        flags.append("mood")
    return flags


def record(db, clinic, user, pid, systolic, diastolic, seen_on=None, temp=None, bleeding="", feeding="", mood_concern=False, note="", now=None):
    """Record one postnatal contact for the woman's latest delivery, within six weeks of it. Returns its id."""
    cid, today = clinic["id"], _today(clinic, now)
    _woman(db, clinic, pid)
    d = _delivery(db, cid, pid)
    if not d:
        raise MaternityError("No delivery is recorded for this person. Record the delivery first.")
    born = date.fromisoformat(d["delivered_at"][:10])
    day = today if seen_on in (None, "") else _date(seen_on)
    if day > today:
        raise MaternityError("The date cannot be in the future.")
    if day < born:
        raise MaternityError("The date cannot be before the birth.")
    if (day - born).days > CARE_DAYS:
        raise MaternityError("Postnatal contacts are for the six weeks after birth.")
    if not _whole(systolic, 50, 260):
        raise MaternityError("Give the top blood pressure as a whole number from 50 to 260.")
    if not (_whole(diastolic, 30, 180) and diastolic < systolic):
        raise MaternityError("Give the lower blood pressure as a whole number from 30 to 180, below the top number.")
    tenths = _temp(temp)
    if bleeding not in ("", None) and bleeding not in BLEEDING:
        raise MaternityError("Pick the bleeding, from the list.")
    if feeding not in ("", None) and feeding not in FEEDING:
        raise MaternityError("Pick how the baby is fed, from the list.")
    if not isinstance(mood_concern, bool):
        raise MaternityError("Say whether there is a concern about mood.")
    text = _note(note, 300)
    kid = db.execute("""INSERT INTO postnatal_contacts(clinic_id, patient_id, delivery_id, seen_on, day_after_birth, systolic, diastolic, temp_tenths,
                        bleeding, feeding, mood_concern, note, recorded_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, pid, d["id"], day.isoformat(), (day - born).days, systolic, diastolic, tenths, bleeding or "", feeding or "",
                      1 if mood_concern else 0, text, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "postnatal.contact", "postnatal_contact", kid,
              "flag" if flags_of(systolic, diastolic, tenths, bleeding or "", mood_concern) else "ok")
    return kid


def strike(db, clinic, user, contact_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    row = db.execute("SELECT * FROM postnatal_contacts WHERE id = ? AND clinic_id = ?", (contact_id, cid)).fetchone() if _is_id(contact_id) else None
    if not row:
        raise MaternityError("That contact was not found.")
    if row["void_reason"]:
        raise MaternityError("That contact is already struck out.")
    if row["recorded_by"] != user["id"] and not permissions.can_sign(user):
        raise MaternityError("Only the person who recorded it, a dentist or a manager can strike it out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise MaternityError("Pick why it is struck out, from the list.")
    n = db.execute("UPDATE postnatal_contacts SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ? AND void_reason = ''",
                   (reason, today.isoformat(), user["id"], contact_id, cid)).rowcount
    if n != 1:
        raise MaternityError("That contact has just changed. Look at it again.")
    audit.log(db, cid, user["id"], "postnatal.strike", "postnatal_contact", contact_id, reason)


# ----------------------------------------------------------------------------------------------------------------------------- what to show
def schedule(born, contacts, today):
    """The four WHO windows: the days they run, whether a standing contact fell in each, whether it is open today, and whether it closed with none."""
    kept = [c["day_after_birth"] for c in contacts if not c["void_reason"]]
    age = (today - born).days
    rows = []
    for key, label, first, last in WINDOWS:
        met = any(first <= d <= last for d in kept)
        rows.append({"key": key, "label": label, "from": (born + timedelta(days=first)).isoformat(), "to": (born + timedelta(days=last)).isoformat(),
                     "met": met, "open": not met and first <= age <= last, "missed": not met and age > last})
    nxt = next((r for r in rows if not r["met"] and not r["missed"]), None)
    return {"rows": rows, "next": nxt, "met": sum(r["met"] for r in rows), "missed": sum(r["missed"] for r in rows)}


def _contact(row):
    r = dict(row)
    r["struck"] = bool(r["void_reason"])
    r["temp"] = f"{r['temp_tenths'] // 10}.{r['temp_tenths'] % 10}" if r["temp_tenths"] is not None else None
    r["flags"] = flags_of(r["systolic"], r["diastolic"], r["temp_tenths"], r["bleeding"], r["mood_concern"])
    return r


def for_delivery(db, cid, delivery, today):
    contacts = [_contact(c) for c in db.execute("SELECT * FROM postnatal_contacts WHERE clinic_id = ? AND delivery_id = ? ORDER BY seen_on DESC, id DESC",
                                                (cid, delivery["id"])).fetchall()]
    born = date.fromisoformat(delivery["delivered_at"][:10])
    kept = [c for c in contacts if not c["struck"]]
    return {"contacts": contacts, "schedule": schedule(born, contacts, today), "latest": kept[0] if kept else None, "born": born.isoformat(),
            "day": (today - born).days, "in_care": (today - born).days <= CARE_DAYS}


def board(db, clinic, now=None):
    """Every woman who gave birth here in the last six weeks, most recent birth first, with the windows met and missed and the next one."""
    cid, today = clinic["id"], _today(clinic, now)
    since = (today - timedelta(days=CARE_DAYS)).isoformat()
    rows, seen = [], set()
    for d in db.execute("""SELECT d.*, p.first_name, p.last_name FROM deliveries d JOIN patients p ON p.id = d.patient_id AND p.clinic_id = d.clinic_id
                           WHERE d.clinic_id = ? AND substr(d.delivered_at, 1, 10) >= ? AND substr(d.delivered_at, 1, 10) <= ?
                           ORDER BY d.delivered_at DESC, d.id DESC""", (cid, since, today.isoformat())).fetchall():
        if d["patient_id"] in seen:
            continue
        seen.add(d["patient_id"])
        s = for_delivery(db, cid, d, today)
        s.update({"patient_id": d["patient_id"], "name": f"{d['first_name']} {d['last_name']}", "delivered_at": d["delivered_at"]})
        rows.append(s)
    return {"rows": rows, "missed": sum(1 for r in rows if r["schedule"]["missed"]), "flagged": sum(1 for r in rows if r["latest"] and r["latest"]["flags"]),
            "today": today.isoformat()}
