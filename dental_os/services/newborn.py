"""Newborn checks (version 0.120). In the first 28 days of life, a clinician records checks of a baby: weight, temperature, breathing rate, feeding,
jaundice and the cord, and whether any of the signs of severe illness was seen. A check is marked for urgent review when any of the seven signs of
severe illness in young infants used in WHO guidance is present: difficulty feeding, convulsions, movement only when stimulated, a breathing rate of
60 a minute or more, severe chest indrawing, a temperature of 37.5 C or more, or below 35.5 C. The mark is a prompt; what to do is the clinician's
decision. For a baby born here with a record of its own (0.118), the weight is compared with the birth weight.
Audit entries say what happened and whether the check was marked, never a reading or a note."""
from datetime import date, timedelta

from . import audit, patients as P, permissions
from .maternity import STRIKE_REASONS, MaternityError, _date, _is_id, _note, _today, _whole
from .postnatal import _temp

NEWBORN_DAYS = 28
FEEDING = {"well": "Feeding well", "difficult": "Difficulty feeding", "not_feeding": "Not feeding"}
JAUNDICE = {"none": "None", "face": "Face and eyes only", "body": "Below the face"}
CORD = {"clean": "Clean and dry", "red": "Red or with pus"}
SIGNS = {"poor_feeding": "Difficulty feeding", "convulsions": "Convulsions", "lethargy": "Moves only when stimulated",
         "fast_breathing": "Breathing 60 a minute or more", "indrawing": "Severe chest indrawing", "hot": "Temperature 37.5 or more",
         "cold": "Temperature below 35.5"}
FAST_BREATHING = 60
HOT_TENTHS, COLD_TENTHS = 375, 355


def signs_of(row):
    """The signs of severe illness present in a check, in a fixed order."""
    out = []
    if row["feeding"] in ("difficult", "not_feeding"):
        out.append("poor_feeding")
    if row["convulsions"]:
        out.append("convulsions")
    if row["lethargy"]:
        out.append("lethargy")
    if row["resp_rate"] is not None and row["resp_rate"] >= FAST_BREATHING:
        out.append("fast_breathing")
    if row["chest_indrawing"]:
        out.append("indrawing")
    if row["temp_tenths"] is not None and row["temp_tenths"] >= HOT_TENTHS:
        out.append("hot")
    if row["temp_tenths"] is not None and row["temp_tenths"] < COLD_TENTHS:
        out.append("cold")
    return out


def _baby(db, clinic, pid):
    person = P.get(db, clinic["id"], pid) if _is_id(pid) else None
    if not person:
        raise MaternityError("That person was not found.")
    if person["anonymised_on"]:
        raise MaternityError("That person has been anonymised.")
    try:
        born = date.fromisoformat((person["dob"] or "")[:10])
    except ValueError:
        born = None
    if not born:
        raise MaternityError("Give this baby's date of birth on the record first.")
    return person, born


def _flag(value):
    if not isinstance(value, bool):
        raise MaternityError("Say yes or no for each sign.")
    return 1 if value else 0


def record(db, clinic, user, pid, seen_on=None, weight_g=None, temp=None, resp_rate=None, feeding="", jaundice="", cord="", convulsions=False,
           lethargy=False, chest_indrawing=False, note="", now=None):
    """Record one check of a baby in its first 28 days. Returns its id."""
    cid, today = clinic["id"], _today(clinic, now)
    _person, born = _baby(db, clinic, pid)
    day = today if seen_on in (None, "") else _date(seen_on)
    if day > today:
        raise MaternityError("The date cannot be in the future.")
    if day < born:
        raise MaternityError("The date cannot be before the birth.")
    if (day - born).days > NEWBORN_DAYS:
        raise MaternityError("Newborn checks are for the first 28 days of life.")
    if weight_g is not None and not _whole(weight_g, 300, 7000):
        raise MaternityError("Give the weight as a whole number of grams from 300 to 7000.")
    tenths = _temp(temp)
    if resp_rate is not None and not _whole(resp_rate, 10, 150):
        raise MaternityError("Give the breathing rate as a whole number from 10 to 150 a minute.")
    if feeding not in FEEDING:
        raise MaternityError("Pick how the baby is feeding, from the list.")
    if jaundice not in ("", None) and jaundice not in JAUNDICE:
        raise MaternityError("Pick the jaundice, from the list.")
    if cord not in ("", None) and cord not in CORD:
        raise MaternityError("Pick the state of the cord, from the list.")
    flags = (_flag(convulsions), _flag(lethargy), _flag(chest_indrawing))
    text = _note(note, 300)
    row = {"feeding": feeding, "convulsions": flags[0], "lethargy": flags[1], "resp_rate": resp_rate, "chest_indrawing": flags[2], "temp_tenths": tenths}
    kid = db.execute("""INSERT INTO newborn_checks(clinic_id, patient_id, seen_on, day_of_life, weight_g, temp_tenths, resp_rate, feeding, jaundice, cord,
                        convulsions, lethargy, chest_indrawing, note, recorded_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, pid, day.isoformat(), (day - born).days, weight_g, tenths, resp_rate, feeding, jaundice or "", cord or "", *flags, text,
                      user["id"])).lastrowid
    audit.log(db, cid, user["id"], "newborn.check", "newborn_check", kid, "danger" if signs_of(row) else "ok")
    return kid


def strike(db, clinic, user, check_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    row = db.execute("SELECT * FROM newborn_checks WHERE id = ? AND clinic_id = ?", (check_id, cid)).fetchone() if _is_id(check_id) else None
    if not row:
        raise MaternityError("That check was not found.")
    if row["void_reason"]:
        raise MaternityError("That check is already struck out.")
    if row["recorded_by"] != user["id"] and not permissions.can_sign(user):
        raise MaternityError("Only the person who recorded it, a dentist or a manager can strike it out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise MaternityError("Pick why it is struck out, from the list.")
    n = db.execute("UPDATE newborn_checks SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ? AND void_reason = ''",
                   (reason, today.isoformat(), user["id"], check_id, cid)).rowcount
    if n != 1:
        raise MaternityError("That check has just changed. Look at it again.")
    audit.log(db, cid, user["id"], "newborn.strike", "newborn_check", check_id, reason)


# ----------------------------------------------------------------------------------------------------------------------------- what to show
def _birth_weight(db, cid, pid):
    r = db.execute("SELECT weight_g FROM births WHERE clinic_id = ? AND baby_patient_id = ?", (cid, pid)).fetchone()
    return r["weight_g"] if r else None


def for_baby(db, clinic, pid, now=None):
    """A baby's checks, newest first, each with its signs and the change from the birth weight when it is known."""
    cid, today = clinic["id"], _today(clinic, now)
    person = P.get(db, cid, pid)
    try:
        born = date.fromisoformat((person["dob"] or "")[:10]) if person else None
    except ValueError:
        born = None
    birth_weight = _birth_weight(db, cid, pid)
    checks = []
    for c in db.execute("SELECT * FROM newborn_checks WHERE clinic_id = ? AND patient_id = ? ORDER BY seen_on DESC, id DESC", (cid, pid)).fetchall():
        r = dict(c)
        r["struck"] = bool(r["void_reason"])
        r["signs"] = signs_of(r)
        r["temp"] = f"{r['temp_tenths'] // 10}.{r['temp_tenths'] % 10}" if r["temp_tenths"] is not None else None
        r["change_g"] = r["weight_g"] - birth_weight if birth_weight and r["weight_g"] else None
        r["change_pct"] = round((r["weight_g"] - birth_weight) * 100.0 / birth_weight, 1) if birth_weight and r["weight_g"] else None
        checks.append(r)
    kept = [c for c in checks if not c["struck"]]
    day = (today - born).days if born else None
    return {"checks": checks, "latest": kept[0] if kept else None, "born": born.isoformat() if born else None, "day": day,
            "newborn": day is not None and 0 <= day <= NEWBORN_DAYS, "birth_weight": birth_weight}


def board(db, clinic, now=None):
    """Every baby born here in the last 28 days with a record of its own, the most recent first, with the latest check and its signs."""
    cid, today = clinic["id"], _today(clinic, now)
    since = (today - timedelta(days=NEWBORN_DAYS)).isoformat()
    rows = []
    for b in db.execute("""SELECT p.id, p.first_name, p.last_name, p.dob FROM births b JOIN patients p ON p.id = b.baby_patient_id AND p.clinic_id = b.clinic_id
                           WHERE b.clinic_id = ? AND p.anonymised_on IS NULL AND substr(p.dob, 1, 10) >= ? AND substr(p.dob, 1, 10) <= ?
                           ORDER BY p.dob DESC, p.id DESC""", (cid, since, today.isoformat())).fetchall():
        s = for_baby(db, clinic, b["id"], now=now)
        s.update({"patient_id": b["id"], "name": f"{b['first_name']} {b['last_name']}"})
        rows.append(s)
    return {"rows": rows, "danger": sum(1 for r in rows if r["latest"] and r["latest"]["signs"]),
            "unchecked": sum(1 for r in rows if not r["latest"]), "today": today.isoformat()}
