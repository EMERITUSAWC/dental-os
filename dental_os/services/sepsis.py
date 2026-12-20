"""Suspected sepsis in people aged 16 or over, on a visit that is going on (version 0.166).

NICE guidance on suspected sepsis in people aged 16 or over in acute hospital settings (recommendations dated 2024 and 2025, guideline NG253) sorts
a person with a suspected infection by their National Early Warning Score 2 (NEWS2) and other criteria:

  high       NEWS2 7 or more, or another high-risk criterion (or a single parameter scoring 3 caused by the infection): broad-spectrum antibiotics
             within 1 hour of the score, an urgent clinical review, and a blood gas with lactate
  moderate   NEWS2 5 or 6, or another moderate-risk criterion: a review with the venous lactate result within 1 hour
  low        NEWS2 1 to 4, or 0 with clinical concern: a review within 1 hour, and antibiotics may be held back for up to 6 hours while more is found out
  very low   NEWS2 0 and no concern: no set times

A clinician records the screen (the score and the criteria; the band is worked out from them), then the steps with their times: the review, the
lactate and the antibiotics. The screen is closed as treated for sepsis or as not sepsis. The board shows each open screen with the minutes since
it was made and what is overdue; the report gives, for a range of days, the screens by band, the share of high-risk screens with antibiotics
within 1 hour and the median minutes, and the share of moderate and low-risk screens reviewed within 1 hour.
The criteria are the clinician's judgement; this code does not decide that someone has sepsis. Audit entries say what happened and the band,
never a note.

0.189: the NEWS2 can come from a set of nursing readings (0.90). The clinician picks a set taken on the same visit, not struck out, at or before
the time of the screen. The score is the set's own; when a score is typed as well it must be the same. The set is kept with the screen
(sepsis_screen_readings), and the screen shows when the set was taken and which single readings scored 3, which NICE lists among the high-risk
criteria when the infection causes it. Whether it does is still the clinician's call: the box is not ticked for them. A set struck out later
is shown as struck out; the screen keeps the score it was made with."""
from statistics import median

from . import audit, permissions, visits as V
from .timeutil import now_local, parse_date, parse_dt, to_str

BANDS = {"high": "High risk", "moderate": "Moderate risk", "low": "Low risk", "very_low": "Very low risk"}
OUTCOMES = {"treated": "Treated for sepsis", "not_sepsis": "Not sepsis"}
STEPS = {"review": "Clinical review", "lactate": "Lactate taken", "antibiotics": "Antibiotics given"}
PARTS = {"resp": "Breathing rate", "spo2": "Oxygen level", "oxygen": "Oxygen given", "systolic": "Top blood pressure", "pulse": "Pulse",
         "consciousness": "Consciousness", "temperature": "Temperature"}                  # the NEWS2 parts, as nursing.news2 names them (0.189)
HOUR, DEFER_HOURS, MIN_AGE = 60, 6, 16
TIME_HELP = "Give the time as 2026-12-31 14:30."


class SepsisError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _clinical(user):
    if not permissions.can_clinical(user):
        raise SepsisError("Only clinical staff can record a sepsis screen.")


def _time(at, now, floor=None, too_early="The time cannot be before the screen."):
    if at in (None, ""):
        when = now
    else:
        try:
            when = parse_dt(str(at).strip().replace("T", " ")[:16])
        except ValueError:
            raise SepsisError(TIME_HELP)
    if when > now:
        raise SepsisError("The time cannot be in the future.")
    if floor and when < parse_dt(floor):
        raise SepsisError(too_early)
    return when


def band(news2, other_high=False, other_moderate=False, concern=False):
    if news2 >= 7 or other_high:
        return "high"
    if news2 >= 5 or other_moderate:
        return "moderate"
    if news2 >= 1 or concern:
        return "low"
    return "very_low"


def _age(dob, on):
    born = parse_date(dob)
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def _observation(db, cid, observation_id, visit, when):
    """The set of nursing readings a screen takes its score from (0.189)."""
    row = db.execute("SELECT * FROM nursing_observations WHERE id = ? AND clinic_id = ?", (observation_id, cid)).fetchone() \
        if _id(observation_id) else None
    if not row:
        raise SepsisError("That set of readings was not found.")
    if row["visit_id"] != visit["id"]:
        raise SepsisError("Pick a set of readings taken on this visit.")
    if row["void_reason"]:
        raise SepsisError("That set of readings is struck out.")
    if parse_dt(row["taken_at"]) > when:
        raise SepsisError("That set of readings was taken after the screen.")
    return row


def screen(db, clinic, user, visit_id, news2, other_high=False, other_moderate=False, concern=False, at=None, now=None, observation_id=None):
    """Record a screen for suspected sepsis on a visit that is going on. One open screen per visit. The score can come from a set of nursing
    readings (observation_id)."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    visit = V.get(db, cid, visit_id) if _id(visit_id) else None
    if not visit or visit["status"] != "in":
        raise SepsisError("Pick a visit that is going on.")
    person = db.execute("SELECT dob FROM patients WHERE id = ? AND clinic_id = ?", (visit["patient_id"], cid)).fetchone()
    if not person or not person["dob"]:
        raise SepsisError("Add the date of birth first: this screen is for people aged 16 or over.")
    if (observation_id in (None, "") or news2 is not None) and (not _id(news2) or not 0 <= news2 <= 20):
        raise SepsisError("Give the NEWS2 score, from 0 to 20.")
    when = _time(at, now, visit["arrived_at"], "The screen cannot be before the visit began.")
    obs = None if observation_id in (None, "") else _observation(db, cid, observation_id, visit, when)
    if obs is not None:
        if news2 is not None and news2 != obs["news_score"]:
            raise SepsisError("The NEWS2 typed differs from the readings chosen. Leave the score blank to take it from the readings.")
        news2 = obs["news_score"]
    if _age(person["dob"], when.date()) < MIN_AGE:
        raise SepsisError("This screen is for people aged 16 or over.")
    if db.execute("SELECT 1 FROM sepsis_screens WHERE clinic_id = ? AND visit_id = ? AND closed_at IS NULL", (cid, visit["id"])).fetchone():
        raise SepsisError("This visit already has an open sepsis screen.")
    flags = [1 if bool(x) else 0 for x in (other_high, other_moderate, concern)]
    b = band(news2, *flags)
    sid = db.execute("""INSERT INTO sepsis_screens(clinic_id, patient_id, visit_id, news2, other_high, other_moderate, concern, band, screened_at, screened_by)
                        VALUES (?,?,?,?,?,?,?,?,?,?)""", (cid, visit["patient_id"], visit["id"], news2, *flags, b, to_str(when), user["id"])).lastrowid
    if obs is not None:
        db.execute("INSERT INTO sepsis_screen_readings(clinic_id, screen_id, observation_id) VALUES (?,?,?)", (cid, sid, obs["id"]))
    audit.log(db, cid, user["id"], "sepsis.screen", "visit", visit["id"], b)
    return sid


def readings_for_visit(db, cid, visit_id, limit=10):
    """Sets of nursing readings on a visit that are not struck out, newest first: the ones a screen can take its score from."""
    return db.execute("""SELECT * FROM nursing_observations WHERE clinic_id = ? AND visit_id = ? AND void_reason = ''
                         ORDER BY taken_at DESC, id DESC LIMIT ?""", (cid, visit_id, limit)).fetchall()


def reading(db, cid, screen_id):
    """The set of readings a screen took its score from, with the single readings that scored 3, or None when the score was typed."""
    from . import nursing as N
    row = db.execute("""SELECT o.* FROM sepsis_screen_readings r JOIN nursing_observations o ON o.id = r.observation_id
                        WHERE r.clinic_id = ? AND r.screen_id = ?""", (cid, screen_id)).fetchone()
    if not row:
        return None
    _total, _level, parts = N.news2(row["resp_rate"], row["spo2"], bool(row["on_oxygen"]), row["systolic"], row["pulse"], row["consciousness"],
                                    row["temp_tenths"], row["spo2_scale"])
    out = dict(row)
    out["threes"] = [k for k, v in parts.items() if v == 3]
    out["voided"] = bool(row["void_reason"])
    return out


def _get(db, cid, screen_id):
    row = db.execute("SELECT * FROM sepsis_screens WHERE id = ? AND clinic_id = ?", (screen_id, cid)).fetchone() if _id(screen_id) else None
    if not row:
        raise SepsisError("That sepsis screen was not found.")
    return row


def step(db, clinic, user, screen_id, name, at=None, now=None):
    """Record when the review was done, the lactate was taken or the antibiotics were given. Each once."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    row = _get(db, cid, screen_id)
    if row["closed_at"]:
        raise SepsisError("The screen is closed.")
    if not isinstance(name, str) or name not in STEPS:
        raise SepsisError("Pick the step, from the list.")
    if row[name + "_at"]:
        raise SepsisError("That step is already recorded.")
    when = _time(at, now, row["screened_at"])
    db.execute(f"UPDATE sepsis_screens SET {name}_at = ?, {name}_by = ? WHERE id = ? AND clinic_id = ?", (to_str(when), user["id"], row["id"], cid))
    audit.log(db, cid, user["id"], "sepsis." + name, "visit", row["visit_id"], "")


def close(db, clinic, user, screen_id, outcome, at=None, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    row = _get(db, cid, screen_id)
    if row["closed_at"]:
        raise SepsisError("The screen is already closed.")
    if not isinstance(outcome, str) or outcome not in OUTCOMES:
        raise SepsisError("Pick the outcome, from the list.")
    if outcome == "treated" and not row["antibiotics_at"]:
        raise SepsisError("Record the antibiotics before closing as treated.")
    if not row["review_at"]:
        raise SepsisError("Record the clinical review before closing the screen.")
    last = max(x for x in (row["screened_at"], row["review_at"], row["lactate_at"], row["antibiotics_at"]) if x)
    when = _time(at, now, last, "The screen cannot be closed before its last step.")
    db.execute("UPDATE sepsis_screens SET outcome = ?, closed_at = ?, closed_by = ? WHERE id = ? AND clinic_id = ?",
               (outcome, to_str(when), user["id"], row["id"], cid))
    audit.log(db, cid, user["id"], "sepsis.close", "visit", row["visit_id"], outcome)


def _minutes(a, b):
    return int((parse_dt(b) - parse_dt(a)).total_seconds() // 60)


def overdue(row, now):
    """The steps past their time on an open screen, by band."""
    if row["closed_at"]:
        return []
    age = _minutes(row["screened_at"], to_str(now))
    out = []
    if row["band"] == "high" and not row["antibiotics_at"] and age > HOUR:
        out.append("antibiotics")
    if row["band"] in ("high", "moderate", "low") and not row["review_at"] and age > HOUR:
        out.append("review")
    if row["band"] == "moderate" and not row["lactate_at"] and age > HOUR:
        out.append("lactate")
    if row["band"] == "low" and not row["antibiotics_at"] and age > DEFER_HOURS * 60:
        out.append("decision")
    return out


def board(db, clinic, now=None):
    """Open screens, high risk first, then the oldest, with the minutes since the screen and what is overdue."""
    cid, now = clinic["id"], _now(clinic, now)
    rows = db.execute("""SELECT s.*, p.first_name, p.last_name, v.visit_type FROM sepsis_screens s
                         JOIN patients p ON p.id = s.patient_id AND p.clinic_id = s.clinic_id JOIN visits v ON v.id = s.visit_id AND v.clinic_id = s.clinic_id
                         WHERE s.clinic_id = ? AND s.closed_at IS NULL
                         ORDER BY CASE s.band WHEN 'high' THEN 0 WHEN 'moderate' THEN 1 WHEN 'low' THEN 2 ELSE 3 END, s.screened_at, s.id""",
                      (cid,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["minutes"] = max(0, _minutes(r["screened_at"], to_str(now)))
        d["overdue"] = overdue(r, now)
        out.append(d)
    return out


def for_patient(db, cid, patient_id):
    return db.execute("SELECT * FROM sepsis_screens WHERE clinic_id = ? AND patient_id = ? ORDER BY screened_at DESC, id DESC", (cid, patient_id)).fetchall()


def report(db, clinic, start, end):
    """Screens made between two dates (at most a year apart) by band and outcome, the share of high-risk screens with antibiotics within 1 hour and
    the median minutes to antibiotics, and the share of moderate and low-risk screens reviewed within 1 hour."""
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise SepsisError("Give both dates as 2026-12-31.")
    if last < first:
        raise SepsisError("The end date must not be before the start date.")
    if (last - first).days > 366:
        raise SepsisError("Pick a range of one year or less.")
    rows = db.execute("SELECT * FROM sepsis_screens WHERE clinic_id = ? AND substr(screened_at, 1, 10) BETWEEN ? AND ?",
                      (clinic["id"], first.isoformat(), last.isoformat())).fetchall()

    def pct(part, whole):
        return round(100 * part / whole) if whole else None

    high = [r for r in rows if r["band"] == "high"]
    abx = [_minutes(r["screened_at"], r["antibiotics_at"]) for r in high if r["antibiotics_at"]]
    others = [r for r in rows if r["band"] in ("moderate", "low")]
    reviewed = [r for r in others if r["review_at"] and _minutes(r["screened_at"], r["review_at"]) <= HOUR]
    return {"screens": len(rows), "by_band": {k: sum(1 for r in rows if r["band"] == k) for k in BANDS},
            "by_outcome": {k: sum(1 for r in rows if r["outcome"] == k) for k in OUTCOMES}, "open": sum(1 for r in rows if not r["closed_at"]),
            "high_abx_in_hour": pct(sum(1 for m in abx if m <= HOUR), len(high)), "high_abx_median": median(abx) if abx else None,
            "reviewed_in_hour": pct(len(reviewed), len(others))}
