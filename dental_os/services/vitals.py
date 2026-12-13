"""Vital signs taken at a visit: blood pressure, pulse, temperature, oxygen, blood sugar.
Blood pressure is graded against two levels the clinic sets. The defaults follow a dental school's clinic manual (University of
Oklahoma College of Dentistry): from 160/100, put off planned treatment and refer to a doctor; from 180/110, no treatment of any kind
without a doctor's advice. Below 90/60, watch for fainting. The clinic's dentists decide the levels they use.

0.92: the National Early Warning Score 2 (NEWS2) of the Royal College of Physicians (2017). When all seven readings are taken (breathing
rate, oxygen saturation, air or oxygen, top blood pressure number, pulse, consciousness on the ACVPU scale, temperature), each gets 0 to 3
points by the RCP bands and the points are added up. Risk: 0 to 4 is low; a 3 in any one reading needs an urgent ward review; 5 or 6 is
medium (urgent response); 7 or more is high (emergency response). Only SpO2 scale 1 is built; scale 2, for people with hypercapnic
respiratory failure on a clinician's direction, is not. The score helps staff notice a person getting worse. It does not replace their
judgement."""
from . import audit
from .timeutil import now_local

RANGES = {"bp_systolic": (60, 260), "bp_diastolic": (30, 160), "pulse": (30, 220), "temperature_c": (30.0, 43.0),
          "spo2": (50, 100), "glucose_mmol": (1.0, 40.0), "resp_rate": (2, 80)}
CONSCIOUSNESS = {"A": "Alert", "C": "New confusion", "V": "Responds to voice", "P": "Responds to pain", "U": "Unresponsive"}
OXYGEN = {"air": 0, "oxygen": 1}
NEWS2_KEYS = ("resp_rate", "spo2", "on_oxygen", "bp_systolic", "pulse", "consciousness", "temperature_c")
RISKS = {"low": "Low risk", "red": "One reading scores 3: urgent ward review", "medium": "Medium risk: urgent response",
         "high": "High risk: emergency response"}


# The ward's own words for the five levels, so the one scoring table in services/nursing.py can be used from this page.
_NURSING_LEVEL = {"A": "alert", "C": "confusion", "V": "voice", "P": "pain", "U": "unresponsive"}
_NURSING_PARTS = {"resp": "resp_rate", "spo2": "spo2", "oxygen": "on_oxygen", "systolic": "bp_systolic", "pulse": "pulse",
                  "consciousness": "consciousness", "temperature": "temperature_c"}


def news2(vals):
    """The NEWS2 score for one set of readings, or None when any of the seven is missing.
    The bands live in services/nursing.py only, so this page and the ward board can never disagree."""
    if any(vals.get(k) is None for k in NEWS2_KEYS):
        return None
    from . import nursing
    total, level, parts = nursing.news2(vals["resp_rate"], vals["spo2"], bool(vals["on_oxygen"]), vals["bp_systolic"], vals["pulse"],
                                        _NURSING_LEVEL[vals["consciousness"]], round(float(vals["temperature_c"]) * 10))
    return {"score": total, "red": 3 in parts.values(), "risk": "red" if level == "low_medium" else level,
            "parts": {_NURSING_PARTS[k]: v for k, v in parts.items()}}


def is_adult(person, today):
    """NEWS2 is for people of 16 and over. The rule is nursing's, so the two screens always agree. No usable date of birth counts as an adult."""
    from . import nursing
    return nursing.is_adult(person, today)


def _choice(raw, allowed, message):
    raw = (raw or "").strip() if isinstance(raw, str) else ""
    if not raw:
        return None
    if raw not in allowed:
        raise VitalsError(message)
    return raw
GRADES = {"ok": "In range", "low": "Low: watch for fainting", "amber": "High: put off planned treatment and refer to a doctor",
          "red": "Very high: no treatment without a doctor's advice"}


class VitalsError(Exception):
    pass


def _num(raw, key):
    raw = (str(raw).strip() if raw is not None else "")
    if not raw:
        return None
    try:
        v = float(raw.replace(",", "."))
    except ValueError:
        raise VitalsError("Use numbers only for the readings.")
    lo, hi = RANGES[key]
    if not lo <= v <= hi:
        raise VitalsError("A reading is outside what a person can have. Check it was typed right.")
    return v if isinstance(lo, float) else int(round(v))


def parse_level(text):
    try:
        s, d = (int(x) for x in (text or "").split("/"))
    except ValueError:
        raise VitalsError("Write a blood pressure level like 160/100.")
    if not (80 <= s <= 260 and 40 <= d <= 160):
        raise VitalsError("Write a blood pressure level like 160/100.")
    return s, d


def grade(clinic, sys_, dia):
    if sys_ is None or dia is None:
        return None
    rs, rd = parse_level(clinic["bp_red"])
    as_, ad = parse_level(clinic["bp_amber"])
    if sys_ >= rs or dia >= rd:
        return "red"
    if sys_ >= as_ or dia >= ad:
        return "amber"
    if sys_ < 90 or dia < 60:
        return "low"
    return "ok"


def record(db, clinic, user_id, pid, form, appointment_id=None):
    cid = clinic["id"]
    person = db.execute("SELECT dob FROM patients WHERE id = ? AND clinic_id = ?", (pid, cid)).fetchone()
    if not person:
        raise VitalsError("That patient was not found.")
    vals = {k: _num(form.get(k), k) for k in RANGES}
    level = _choice(form.get("consciousness"), CONSCIOUSNESS, "Pick how awake the person is from the list.")
    air = _choice(form.get("oxygen"), OXYGEN, "Say whether the person is breathing air or on oxygen.")
    if all(v is None for v in vals.values()):
        raise VitalsError("Enter at least one reading.")
    if (vals["bp_systolic"] is None) != (vals["bp_diastolic"] is None):
        raise VitalsError("Enter both blood pressure numbers.")
    if vals["bp_systolic"] is not None and vals["bp_systolic"] <= vals["bp_diastolic"]:
        raise VitalsError("The top blood pressure number must be higher than the bottom one.")
    if appointment_id and not db.execute("SELECT 1 FROM appointments WHERE id = ? AND clinic_id = ? AND patient_id = ?",
                                         (appointment_id, cid, pid)).fetchone():
        raise VitalsError("That visit does not belong to this patient.")
    now = now_local(clinic["timezone"])
    when = now.strftime("%Y-%m-%d %H:%M")
    on_oxygen = OXYGEN[air] if air else None
    score = news2(dict(vals, consciousness=level, on_oxygen=on_oxygen)) if is_adult(person, now.date()) else None
    vid = db.execute(
        """INSERT INTO vitals(clinic_id, patient_id, appointment_id, taken_at, bp_systolic, bp_diastolic, pulse, temperature_c, spo2,
                              glucose_mmol, note, recorded_by, resp_rate, on_oxygen, consciousness, news2, news2_red)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (cid, pid, appointment_id or None, when, vals["bp_systolic"], vals["bp_diastolic"], vals["pulse"], vals["temperature_c"],
         vals["spo2"], vals["glucose_mmol"], (form.get("note") or "").strip()[:300] or None, user_id,
         vals["resp_rate"], on_oxygen, level, score["score"] if score else None, (1 if score["red"] else 0) if score else None)).lastrowid
    audit.log(db, cid, user_id, "vitals.record", "patient", pid)
    return vid, grade(clinic, vals["bp_systolic"], vals["bp_diastolic"])


def history(db, cid, pid, limit=20):
    return db.execute("""SELECT v.*, u.display_name AS by_name FROM vitals v LEFT JOIN users u ON u.id = v.recorded_by
                         WHERE v.clinic_id = ? AND v.patient_id = ? ORDER BY v.taken_at DESC, v.id DESC LIMIT ?""", (cid, pid, limit)).fetchall()


def latest_today(db, clinic, pid):
    """Today's latest blood pressure and its grade, for the alert bar."""
    day = now_local(clinic["timezone"]).date().isoformat()
    row = db.execute("""SELECT * FROM vitals WHERE clinic_id = ? AND patient_id = ? AND taken_at >= ? AND bp_systolic IS NOT NULL
                        ORDER BY taken_at DESC, id DESC LIMIT 1""", (clinic["id"], pid, day)).fetchone()
    if not row:
        return None
    return {"row": row, "grade": grade(clinic, row["bp_systolic"], row["bp_diastolic"])}


def risk_of(row):
    """The NEWS2 risk of a stored set, from its score and its single-red mark, or None when it has no score."""
    if row["news2"] is None:
        return None
    total = row["news2"]
    return "high" if total >= 7 else "medium" if total >= 5 else "red" if row["news2_red"] else "low"


def latest_news2(db, cid, pid):
    """The newest set of readings that has a NEWS2 score: {"score", "risk", "taken_at"}, or None."""
    row = db.execute("""SELECT * FROM vitals WHERE clinic_id = ? AND patient_id = ? AND news2 IS NOT NULL
                        ORDER BY taken_at DESC, id DESC LIMIT 1""", (cid, pid)).fetchone()
    if not row:
        return None
    return {"score": row["news2"], "risk": risk_of(row), "taken_at": row["taken_at"]}


def save_levels(db, clinic, user_id, amber, red):
    a, r = parse_level(amber), parse_level(red)
    if not (r[0] > a[0] and r[1] > a[1]):
        raise VitalsError("The very high level must be above the high level.")
    db.execute("UPDATE clinics SET bp_amber = ?, bp_red = ? WHERE id = ?", (f"{a[0]}/{a[1]}", f"{r[0]}/{r[1]}", clinic["id"]))
    audit.log(db, clinic["id"], user_id, "settings.bp_levels", None, None, f"{a[0]}/{a[1]} {r[0]}/{r[1]}")
