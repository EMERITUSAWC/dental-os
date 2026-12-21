"""The maternity early warning score, MEWS (version 0.141). A midwife or clinician records a set of six readings for a woman who is pregnant (a
pregnancy going on) or within 42 days of a birth recorded here: breathing rate, oxygen saturation, temperature, pulse, and top and lower blood
pressure, and whether anyone is concerned about her. Each reading scores 0, 1 or 2 and the points are added (0 to 12).

The bands are those of the new national MEWS for England (Edwards et al., "Development of a national maternity early warning score: centile based
score development and Delphi informed escalation pathways", BMJ Medicine 2024, table 2 for pregnancy and table 3 for after birth, where only the
pulse bands differ). Oxygen saturation scores only when low.
What the score prompts, from the same paper's Delphi results: every score other than 0 with no concern prompts contact with the midwife; a clinician
is contacted from a score of 2, more senior as the score rises; the readings are repeated hourly for a score of 0 with a concern, every 30 minutes
from 1, every 15 minutes from 5, and continuously from 8. The prompts are shown, not acted on: the response is the team's.
NEWS2 (0.90) is not used for pregnancy because normal pregnancy changes the readings.
Since 0.212 the pulse bands after birth are used only from 48 hours after the birth, as the national chart says ("The section pulse (from 48
hours after birth) cut-offs should be used for all women from 48 hours after birth"); before then the pregnancy bands are used. Each set keeps
which pulse bands it was scored on (pulse_chart), so a set recorded before 0.212 keeps the score it was given.
Audit entries say what happened and the score, never a reading."""
from datetime import date, timedelta

POSTNATAL_PULSE_AFTER = timedelta(hours=48)


from . import audit, permissions
from .maternity import STRIKE_REASONS, MaternityError, _is_id, _whole, _woman, current
from .nursing import _tenths
from .postnatal import CARE_DAYS
from .timeutil import now_local, parse_dt, to_str

# (2 at or below, 1 at or below, 1 at or above, 2 at or above); between the middle two scores 0
BANDS = {
    "resp_rate": (6, 8, 22, 25),
    "temp_tenths": (348, 355, 373, 376),
    "systolic": (93, 100, 136, 145),
    "diastolic": (56, 61, 89, 97),
}
PULSE = {"antenatal": (62, 70, 113, 122), "postnatal": (50, 57, 99, 108)}
PERIODS = {"antenatal": "Pregnancy", "postnatal": "After birth"}
PART_WORDS = {"resp_rate": "Breathing rate", "spo2": "Oxygen level", "temp_tenths": "Temperature", "pulse": "Pulse", "systolic": "Top blood pressure",
              "diastolic": "Lower blood pressure"}
TIME_HELP = "Give the time as 2026-12-31 14:30."


def _band(value, b):
    low2, low1, high1, high2 = b
    if value <= low2 or value >= high2:
        return 2
    if value <= low1 or value >= high1:
        return 1
    return 0


def _spo2(value):
    return 2 if value <= 92 else (1 if value <= 94 else 0)


def score(period, resp_rate, spo2, temp_tenths, pulse, systolic, diastolic):
    parts = {"resp_rate": _band(resp_rate, BANDS["resp_rate"]), "spo2": _spo2(spo2), "temp_tenths": _band(temp_tenths, BANDS["temp_tenths"]),
             "pulse": _band(pulse, PULSE[period]), "systolic": _band(systolic, BANDS["systolic"]), "diastolic": _band(diastolic, BANDS["diastolic"])}
    return sum(parts.values()), parts


def prompts(total, concern):
    """Who to contact and how often to repeat, from the score and whether anyone is concerned."""
    contact = "" if total == 0 and not concern else ("clinician" if total >= 2 else "midwife")
    if total >= 8:
        repeat = "continuous"
    elif total >= 5:
        repeat = "15"
    elif total >= 1:
        repeat = "30"
    elif concern:
        repeat = "60"
    else:
        repeat = ""
    return {"contact": contact, "repeat": repeat}


CONTACT_WORDS = {"midwife": "Contact the midwife", "clinician": "Contact a clinician (more senior as the score rises)"}
REPEAT_WORDS = {"60": "Repeat the readings hourly", "30": "Repeat the readings every 30 minutes", "15": "Repeat the readings every 15 minutes",
                "continuous": "Monitor continuously"}


def _time(text):
    """A time typed as 2026-12-31 14:30 (the browser's 2026-12-31T14:30 too)."""
    text = text.strip().replace("T", " ") if isinstance(text, str) else ""
    try:
        when = parse_dt(text)
    except ValueError:
        raise MaternityError(TIME_HELP)
    if to_str(when) != text:
        raise MaternityError(TIME_HELP)
    return when


def period_of(db, clinic, pid, day):
    """'antenatal' with the pregnancy for a pregnancy going on, 'postnatal' with the pregnancy for a birth here within 42 days, or None."""
    cid = clinic["id"]
    preg = current(db, cid, pid)
    if preg:
        return "antenatal", preg
    d = db.execute("SELECT * FROM deliveries WHERE clinic_id = ? AND patient_id = ? ORDER BY delivered_at DESC, id DESC LIMIT 1", (cid, pid)).fetchone()
    if d:
        if 0 <= (day - date.fromisoformat(d["delivered_at"][:10])).days <= CARE_DAYS:
            return "postnatal", db.execute("SELECT * FROM pregnancies WHERE id = ? AND clinic_id = ?", (d["pregnancy_id"], cid)).fetchone()
    return None, None


def pulse_chart(db, cid, period, preg, when):
    """The pulse bands for a set taken at `when`: the pregnancy bands in pregnancy and in the first 48 hours after the birth, the after-birth
    bands from then on (0.212)."""
    if period != "postnatal":
        return "antenatal"
    d = db.execute("SELECT delivered_at FROM deliveries WHERE clinic_id = ? AND pregnancy_id = ?", (cid, preg["id"])).fetchone()
    return "postnatal" if d and when >= parse_dt(d["delivered_at"][:16]) + POSTNATAL_PULSE_AFTER else "antenatal"


def record(db, clinic, user, pid, resp_rate, spo2, temp_c, pulse, systolic, diastolic, concern=False, at=None, now=None):
    """Record one set of readings and its score. Returns its id."""
    cid = clinic["id"]
    now = (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)
    _woman(db, clinic, pid)
    when = now if at in (None, "") else _time(at)
    if when > now:
        raise MaternityError("The time cannot be in the future.")
    period, preg = period_of(db, clinic, pid, when.date())
    if not period:
        raise MaternityError("The maternity score is for a pregnancy going on, or up to 42 days after a birth recorded here.")
    if not _whole(resp_rate, 1, 80):
        raise MaternityError("Give the breathing rate as a whole number from 1 to 80 breaths a minute.")
    if not _whole(spo2, 50, 100):
        raise MaternityError("Give the oxygen level as a whole number from 50 to 100.")
    tenths = _tenths(temp_c)
    if tenths is None:
        raise MaternityError("Give the temperature in degrees Celsius with at most one decimal, from 30.0 to 45.0.")
    if not _whole(pulse, 20, 300):
        raise MaternityError("Give the pulse as a whole number from 20 to 300 beats a minute.")
    if not _whole(systolic, 40, 300):
        raise MaternityError("Give the top blood pressure as a whole number from 40 to 300.")
    if not (_whole(diastolic, 20, 200) and diastolic < systolic):
        raise MaternityError("Give the lower blood pressure as a whole number from 20 to 200, below the top number.")
    if not isinstance(concern, bool):
        raise MaternityError("Say yes or no for a concern.")
    chart = pulse_chart(db, cid, period, preg, when)
    total, _ = score(chart, resp_rate, spo2, tenths, pulse, systolic, diastolic)
    rid = db.execute("""INSERT INTO mews_readings(clinic_id, patient_id, period, pregnancy_id, taken_at, resp_rate, spo2, temp_tenths, pulse, systolic,
                        diastolic, concern, score, recorded_by, pulse_chart) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, pid, period, preg["id"], to_str(when), resp_rate, spo2, tenths, pulse, systolic, diastolic, 1 if concern else 0, total,
                      user["id"], chart)).lastrowid
    audit.log(db, cid, user["id"], "mews.record", "mews_reading", rid, str(total))
    return rid


def strike(db, clinic, user, reading_id, reason, now=None):
    cid = clinic["id"]
    now = now or now_local(clinic["timezone"])
    row = db.execute("SELECT * FROM mews_readings WHERE id = ? AND clinic_id = ?", (reading_id, cid)).fetchone() if _is_id(reading_id) else None
    if not row or row["void_reason"]:
        raise MaternityError("That set of readings was not found.")
    if row["recorded_by"] != user["id"] and not permissions.can_sign(user):
        raise MaternityError("Only the person who recorded it, a dentist or a manager can strike it out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise MaternityError("Pick why it is struck out, from the list.")
    db.execute("UPDATE mews_readings SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ?",
               (reason, now.date().isoformat(), user["id"], reading_id, cid))
    audit.log(db, cid, user["id"], "mews.strike", "mews_reading", reading_id, reason)


def _show(row):
    r = dict(row)
    r["pulse_chart"] = r.get("pulse_chart") or r["period"]                 # a set from before 0.212 was scored on its period's pulse bands
    _, r["parts"] = score(r["pulse_chart"], r["resp_rate"], r["spo2"], r["temp_tenths"], r["pulse"], r["systolic"], r["diastolic"])
    r["temp"] = f"{r['temp_tenths'] // 10}.{r['temp_tenths'] % 10}"
    r["prompts"] = prompts(r["score"], bool(r["concern"]))
    return r


def for_patient(db, clinic, pid, now=None, limit=50):
    """A woman's readings, newest first, each with its parts and prompts; whether a score can be recorded now, and for which period."""
    cid = clinic["id"]
    now = now or now_local(clinic["timezone"])
    rows = [_show(r) for r in db.execute("SELECT * FROM mews_readings WHERE clinic_id = ? AND patient_id = ? ORDER BY taken_at DESC, id DESC LIMIT ?",
                                         (cid, pid, limit))]
    period, _ = period_of(db, clinic, pid, now.date())
    kept = [r for r in rows if not r["void_reason"]]
    return {"rows": rows, "latest": kept[0] if kept else None, "period": period}


def watch(db, clinic, hours=24, now=None):
    """Women whose latest standing set in the last `hours` hours has a prompt (a score above 0, or a concern), highest score first."""
    cid = clinic["id"]
    now = now or now_local(clinic["timezone"])
    since = to_str(now - timedelta(hours=hours))
    out = []
    for r in db.execute("""SELECT m.*, p.first_name, p.last_name FROM mews_readings m JOIN patients p ON p.id = m.patient_id AND p.clinic_id = m.clinic_id
                           WHERE m.clinic_id = ? AND m.void_reason = '' AND m.taken_at >= ? AND p.anonymised_on IS NULL
                           AND NOT EXISTS (SELECT 1 FROM mews_readings x WHERE x.clinic_id = m.clinic_id AND x.patient_id = m.patient_id AND x.void_reason = ''
                                           AND (x.taken_at > m.taken_at OR (x.taken_at = m.taken_at AND x.id > m.id)))""", (cid, since)).fetchall():
        s = _show(r)
        if s["prompts"]["contact"]:
            out.append({**s, "name": f"{r['first_name']} {r['last_name']}"})
    out.sort(key=lambda x: (-x["score"], x["taken_at"]))
    return {"rows": out, "since": since}
