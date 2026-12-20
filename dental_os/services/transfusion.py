"""Transfusions (version 0.154), the second part of the blood bank (0.153).

A unit is issued from the fridge for one person whose group is confirmed on two samples and whom the unit suits. At the bedside two staff check it
together: the unit number is typed from the bag's own label and must match, and the system checks the person's group and the unit again. The
transfusion starts only after a baseline set of observations taken within the hour before. Observations are recorded again about fifteen minutes in
and within the hour after the end, and the transfusion is finished, or stopped for a reaction (with the signs seen) or for another reason.

The timings follow NHS Lothian's transfusion monitoring guideline (2023): temperature, pulse, blood pressure and breathing rate no more than 60
minutes before the start of each unit, at 15 minutes, and within 60 minutes of the end; every unit finished within four hours of leaving
temperature-controlled storage. The signs of a reaction offered are the ones that guideline lists. The system marks a missing observation and a
unit running past four hours; it does not decide whether readings mean a reaction, which stays with the clinician.

A unit that is issued and not started is discarded: this version never puts a unit back into stock once it has left the fridge.

0.156: a unit given, in full or stopped after the start, puts the product's price (set by a manager) on the person's account as finished work
("Blood unit"), dated the day the transfusion ended. A unit not used is not charged. A closed accounting period refuses the charge."""
from datetime import timedelta

from . import audit, bloodbank as BB, periodlock, permissions
from .deaths import DeathError, _is_id, _text
from .timeutil import now_local, parse_dt, to_str

BloodError = BB.BloodError
TIME_HELP = "Give the time as 2026-12-31 14:30."
SIGNS = {"fever": "Fever", "rigors": "Shivering (rigors)", "itching": "Itching or rash", "headache": "Headache", "vomiting": "Vomiting or diarrhoea",
         "back_pain": "Severe back pain", "dark_urine": "Dark urine (haemoglobinuria)", "restless": "Restlessness or unexpected drowsiness",
         "collapse": "Collapse or circulatory failure"}
OUTCOMES = {"given": "Given in full", "stopped_reaction": "Stopped: suspected reaction", "stopped_other": "Stopped for another reason",
            "not_used": "Not used: unit discarded"}
BASELINE_BEFORE, FIFTEEN_FROM, FIFTEEN_TO, END_WITHIN, LIMIT_MINUTES = 60, 10, 30, 60, 240
NOTE_MAX = 300


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _time(text, now):
    if text in (None, ""):
        return now
    text = text.strip().replace("T", " ") if isinstance(text, str) else ""
    try:
        when = parse_dt(text)
    except ValueError:
        raise BloodError(TIME_HELP)
    if to_str(when) != text:
        raise BloodError(TIME_HELP)
    if when > now:
        raise BloodError("The time cannot be in the future.")
    return when


def _note(note):
    try:
        return _text(note, NOTE_MAX, "Keep the note to 300 characters or fewer.")
    except DeathError as exc:
        raise BloodError(str(exc))


def _get(db, cid, tid):
    row = db.execute("SELECT * FROM transfusions WHERE id = ? AND clinic_id = ?", (tid, cid)).fetchone() if _is_id(tid) else None
    if not row:
        raise BloodError("That transfusion was not found.")
    return row


def _open(row):
    if row["outcome"]:
        raise BloodError("This transfusion is already finished.")


def _suits(db, cid, pid, unit):
    g = BB.group_of(db, cid, pid)
    if g["state"] != "confirmed":
        raise BloodError("Confirm the person's blood group on two samples before matching units.")
    if BB.compatible(unit["product"], unit["abo"], unit["rhd"], g["abo"], g["rhd"]) is None:
        raise BloodError("This unit does not suit the person's blood group.")


def issue(db, clinic, user, pid, unit_id, now=None):
    """Take a unit out of the fridge for one person. Returns the transfusion's id."""
    cid, at = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise BloodError("Only clinical staff can issue blood.")
    BB._patient(db, cid, pid)
    unit = db.execute("SELECT * FROM blood_units WHERE id = ? AND clinic_id = ?", (unit_id, cid)).fetchone() if _is_id(unit_id) else None
    if not unit or unit["status"] != "stock":
        raise BloodError("That unit is not in stock.")
    if unit["expires_on"] < at.date().isoformat():
        raise BloodError("That unit has expired. Discard it.")
    _suits(db, cid, pid, unit)
    db.execute("UPDATE blood_units SET status = 'issued' WHERE id = ? AND clinic_id = ?", (unit_id, cid))
    tid = db.execute("INSERT INTO transfusions(clinic_id, patient_id, unit_id, issued_at, issued_by) VALUES (?,?,?,?,?)",
                     (cid, pid, unit_id, to_str(at), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "transfusion.issue", "transfusion", tid, unit["product"])
    return tid


def bedside_check(db, clinic, user, tid, second_user_id, unit_number, now=None):
    """Two staff check the unit at the bedside: the number typed from the bag's label must match, and the unit must still suit the person."""
    cid, at = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise BloodError("Only clinical staff can check blood at the bedside.")
    row = _get(db, cid, tid)
    _open(row)
    if row["checked_at"]:
        raise BloodError("This unit has already been checked at the bedside.")
    second = db.execute("SELECT * FROM users WHERE id = ? AND clinic_id = ? AND active = 1", (second_user_id, cid)).fetchone() if _is_id(second_user_id) else None
    if not second or not permissions.can_clinical(second):
        raise BloodError("Pick the second checker from the clinical staff.")
    if second["id"] == user["id"]:
        raise BloodError("The second checker must be another person.")
    unit = db.execute("SELECT * FROM blood_units WHERE id = ? AND clinic_id = ?", (row["unit_id"], cid)).fetchone()
    typed = unit_number.strip() if isinstance(unit_number, str) else ""
    if typed != unit["unit_number"]:
        raise BloodError("The unit number does not match the unit issued. Stop and check the bag.")
    _suits(db, cid, row["patient_id"], unit)
    db.execute("UPDATE transfusions SET checked_at = ?, checked_by = ?, second_checker = ? WHERE id = ? AND clinic_id = ?",
               (to_str(at), user["id"], second["id"], tid, cid))
    audit.log(db, cid, user["id"], "transfusion.check", "transfusion", tid, "")


def observe(db, clinic, user, tid, temperature, pulse, systolic, diastolic, resp_rate, taken_at=None, now=None):
    """Record one set of observations. Returns its id."""
    cid, at = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise BloodError("Only clinical staff can record observations.")
    row = _get(db, cid, tid)
    if row["outcome"] == "not_used":
        raise BloodError("This unit was not used.")
    when = _time(taken_at, at)
    if when < parse_dt(row["issued_at"]) - timedelta(minutes=BASELINE_BEFORE):
        raise BloodError("The observations are from before this unit was issued.")
    try:
        temp = float(temperature)
    except (TypeError, ValueError):
        raise BloodError("Give the temperature in degrees Celsius, for example 36.8.")
    if not 30 <= temp <= 45:
        raise BloodError("Give the temperature in degrees Celsius, for example 36.8.")
    vals = {}
    for name, value, low, high, message in (("pulse", pulse, 20, 250, "Give the pulse as a whole number from 20 to 250."),
                                            ("systolic", systolic, 40, 300, "Give the systolic pressure as a whole number from 40 to 300."),
                                            ("diastolic", diastolic, 20, 200, "Give the diastolic pressure as a whole number from 20 to 200."),
                                            ("breathing rate", resp_rate, 4, 80, "Give the breathing rate as a whole number from 4 to 80.")):
        if not _is_id(value) or not low <= value <= high:
            raise BloodError(message)
        vals[name] = value
    if vals["diastolic"] >= vals["systolic"]:
        raise BloodError("The lower blood pressure must be below the upper one.")
    oid = db.execute("""INSERT INTO transfusion_observations(clinic_id, transfusion_id, taken_at, temperature, pulse, systolic, diastolic, resp_rate, recorded_by)
                        VALUES (?,?,?,?,?,?,?,?,?)""", (cid, tid, to_str(when), round(temp, 1), vals["pulse"], vals["systolic"], vals["diastolic"],
                                                         vals["breathing rate"], user["id"])).lastrowid
    audit.log(db, cid, user["id"], "transfusion.observe", "transfusion", tid, "")
    return oid


def _obs(db, cid, tid):
    return [dict(o) for o in db.execute("SELECT * FROM transfusion_observations WHERE clinic_id = ? AND transfusion_id = ? ORDER BY taken_at, id", (cid, tid))]


def start(db, clinic, user, tid, started_at=None, now=None):
    cid, at = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise BloodError("Only clinical staff can start a transfusion.")
    row = _get(db, cid, tid)
    _open(row)
    if not row["checked_at"]:
        raise BloodError("Check the unit at the bedside with a second person first.")
    if row["started_at"]:
        raise BloodError("This transfusion has already started.")
    when = _time(started_at, at)
    if when < parse_dt(row["checked_at"]):
        raise BloodError("The start cannot be before the bedside check.")
    first = when - timedelta(minutes=BASELINE_BEFORE)
    if not any(first <= parse_dt(o["taken_at"]) <= when for o in _obs(db, cid, tid)):
        raise BloodError("Record a baseline set of observations within the hour before the start.")
    db.execute("UPDATE transfusions SET started_at = ? WHERE id = ? AND clinic_id = ?", (to_str(when), tid, cid))
    audit.log(db, cid, user["id"], "transfusion.start", "transfusion", tid, "")


def finish(db, clinic, user, tid, outcome, signs=(), ended_at=None, note="", now=None):
    """End a transfusion that has started: given in full, stopped for a suspected reaction (with at least one sign) or stopped for another reason."""
    cid, at = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise BloodError("Only clinical staff can end a transfusion.")
    row = _get(db, cid, tid)
    _open(row)
    if not row["started_at"]:
        raise BloodError("This transfusion has not started.")
    if not isinstance(outcome, str) or outcome not in ("given", "stopped_reaction", "stopped_other"):
        raise BloodError("Pick how the transfusion ended, from the list.")
    signs = list(signs or ())
    if any(not isinstance(s, str) or s not in SIGNS for s in signs):
        raise BloodError("Pick the signs from the list.")
    if outcome == "stopped_reaction" and not signs:
        raise BloodError("Tick at least one sign of the reaction.")
    if outcome != "stopped_reaction" and signs:
        raise BloodError("Signs of a reaction go with a transfusion stopped for a reaction.")
    when = _time(ended_at, at)
    if when < parse_dt(row["started_at"]):
        raise BloodError("The end cannot be before the start.")
    words = _note(note)
    if outcome == "stopped_other" and not words:
        raise BloodError("Say why the transfusion was stopped.")
    unit = db.execute("SELECT * FROM blood_units WHERE id = ? AND clinic_id = ?", (row["unit_id"], cid)).fetchone()
    amount = BB.prices(db, cid)[unit["product"]]
    proc_id = None
    if amount:                                                  # 0.156: a unit given, in full or stopped after the start, is charged once
        day = when.date().isoformat()
        periodlock.check(db, clinic, day, BloodError)
        proc_id = db.execute("""INSERT INTO procedures(clinic_id, patient_id, code_id, status, fee_p, planned_on, done_on, created_by)
                                VALUES (?,?,?,'done',?,?,?,?)""", (cid, row["patient_id"], BB.code_id(db, cid), amount, day, day, user["id"])).lastrowid
    db.execute("""UPDATE transfusions SET ended_at = ?, outcome = ?, reaction_signs = ?, note = ?, procedure_id = ?, amount_p = ?
                  WHERE id = ? AND clinic_id = ?""", (to_str(when), outcome, ",".join(s for s in SIGNS if s in signs), words, proc_id, amount, tid, cid))
    db.execute("UPDATE blood_units SET status = 'transfused' WHERE id = ? AND clinic_id = ?", (row["unit_id"], cid))
    audit.log(db, cid, user["id"], "transfusion.finish", "transfusion", tid, outcome)


def not_used(db, clinic, user, tid, note="", now=None):
    """A unit issued and not started is not given: it is discarded, never put back into stock."""
    cid, at = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise BloodError("Only clinical staff can mark a unit as not used.")
    row = _get(db, cid, tid)
    _open(row)
    if row["started_at"]:
        raise BloodError("This transfusion has already started. End it instead.")
    words = _note(note)
    db.execute("UPDATE transfusions SET outcome = 'not_used', note = ? WHERE id = ? AND clinic_id = ?", (words, tid, cid))
    db.execute("""UPDATE blood_units SET status = 'discarded', discard_reason = 'returned_late', discarded_on = ?, discarded_by = ?
                  WHERE id = ? AND clinic_id = ?""", (at.date().isoformat(), user["id"], row["unit_id"], cid))
    audit.log(db, cid, user["id"], "transfusion.not_used", "transfusion", tid, "")


def _show(db, cid, t, at):
    t = dict(t)
    obs = _obs(db, cid, t["id"])
    t["observations"] = obs
    t["signs"] = [s for s in t["reaction_signs"].split(",") if s]
    issued = parse_dt(t["issued_at"])
    until = parse_dt(t["ended_at"]) if t["ended_at"] else at
    t["minutes"] = int((until - issued).total_seconds() // 60)
    t["over_limit"] = t["outcome"] != "not_used" and t["minutes"] > LIMIT_MINUTES
    times = [parse_dt(o["taken_at"]) for o in obs]
    t["missing"] = []
    if t["started_at"]:
        s = parse_dt(t["started_at"])
        if not any(s + timedelta(minutes=FIFTEEN_FROM) <= x <= s + timedelta(minutes=FIFTEEN_TO) for x in times):
            if at > s + timedelta(minutes=FIFTEEN_TO) or t["ended_at"]:
                t["missing"].append("fifteen")
    if t["ended_at"]:
        e = parse_dt(t["ended_at"])
        if not any(e <= x <= e + timedelta(minutes=END_WITHIN) for x in times) and at > e + timedelta(minutes=END_WITHIN):
            t["missing"].append("end")
    t["step"] = ("done" if t["outcome"] else "running" if t["started_at"] else "start" if t["checked_at"] else "check")
    return t


MISSING = {"fifteen": "No observations at about 15 minutes", "end": "No observations within an hour of the end"}
STEPS = {"check": "Waiting for the bedside check", "start": "Checked, not started", "running": "Running", "done": "Finished"}


def for_patient(db, clinic, pid, now=None):
    cid, at = clinic["id"], _now(clinic, now)
    rows = db.execute("""SELECT t.*, u.unit_number, u.product, u.abo, u.rhd FROM transfusions t JOIN blood_units u ON u.id = t.unit_id AND u.clinic_id = t.clinic_id
                         WHERE t.clinic_id = ? AND t.patient_id = ? ORDER BY t.issued_at DESC, t.id DESC""", (cid, pid))
    return [_show(db, cid, t, at) for t in rows]


def board(db, clinic, now=None):
    """Transfusions not finished, oldest first, with their step and what is missing, and finished ones of the last day that are missing observations."""
    cid, at = clinic["id"], _now(clinic, now)
    rows = db.execute("""SELECT t.*, u.unit_number, u.product, u.abo, u.rhd, p.first_name, p.last_name FROM transfusions t
                         JOIN blood_units u ON u.id = t.unit_id AND u.clinic_id = t.clinic_id JOIN patients p ON p.id = t.patient_id AND p.clinic_id = t.clinic_id
                         WHERE t.clinic_id = ? AND (t.outcome = '' OR t.ended_at >= ?) ORDER BY t.issued_at, t.id""", (cid, to_str(at - timedelta(days=1))))
    out = [dict(_show(db, cid, t, at), name=f"{t['first_name']} {t['last_name']}") for t in rows]
    return [t for t in out if not t["outcome"] or t["missing"]]
