"""Nursing (version 0.90). A person who is here (an inpatient, a day case or an emergency) has:

  observations   a set of readings (breathing, oxygen, blood pressure, pulse, how awake, temperature, and optionally pain), scored with the National
                 Early Warning Score 2 (NEWS2, Royal College of Physicians, 2017) and kept with the score and the risk level at the time
  a response     when a set is not low risk, who was told or what was called, recorded once with its time
  nursing notes  words, by kind (general, handover, wound, medicines, family)
  a care plan    what the person needs and how it is to be done, stopped when done or when the visit ends
  fluid balance  each amount in or out in millilitres, by route, with totals per day, for the last 24 hours and since arrival (0.111)

A wrong set or note is struck out with a coded reason and stays in the record. The ward board lists everyone in a bed with their latest score, when
the next set is due (from the NEWS2 monitoring frequency), whether it is overdue, whether a response is still needed, their care items and the latest
handover note. NEWS2 is for adults: sets for people under 16 are refused. The oxygen scale is 1 unless a clinician has chosen scale 2 (a target of
88 to 92 percent). This is a record and a prompt, not a clinician: the response to a score is the clinician's decision.
Audit entries say what happened (a level, a reason or a kind) and never the readings or the words typed."""
import re
from datetime import timedelta
from decimal import Decimal

from . import audit, patients as P, permissions, wards as W
from .timeutil import now_local, parse_date, parse_dt, to_str

CONSCIOUSNESS = {"alert": "Alert", "confusion": "New confusion", "voice": "Responds to voice", "pain": "Responds to pain", "unresponsive": "Unresponsive"}
LEVELS = {"low": "Low", "low_medium": "Low to medium", "medium": "Medium", "high": "High"}
RESPONSES = {"nurse_in_charge": "Nurse in charge told", "doctor": "Doctor told", "urgent_review": "Urgent review asked for", "emergency_team": "Emergency team called"}
NOTE_KINDS = {"general": "General", "handover": "Handover", "wound": "Wound", "medicines": "Medicines", "family": "Family"}
NEEDS = {"hygiene": "Hygiene", "mobility": "Moving about", "pressure_care": "Pressure care", "falls_risk": "Falls risk", "nutrition": "Food and drink",
         "wound_care": "Wound care", "pain": "Pain", "infection_control": "Infection control", "other": "Other"}
FLUID_IN = {"oral": "By mouth", "iv": "Into a vein (drip)", "tube": "Feeding tube", "blood": "Blood or blood products", "other_in": "Other in"}
FLUID_OUT = {"urine": "Urine", "vomit": "Vomit", "drain": "Drain", "stool": "Stool", "gastric": "Stomach tube", "other_out": "Other out"}
MAX_ML = 5000
STRIKE_REASONS = {"wrong_person": "Wrong person", "wrong_value": "Wrong value", "duplicate": "Duplicate", "other": "Other"}
BED_TYPES = ("inpatient", "day_case", "emergency")
MAX_NOTE, MAX_INSTRUCTION, MAX_DAYS, MIN_AGE, FIRST_SET_MINUTES, LIST_LIMIT = 1000, 300, 366, 16, 60, 200
TIME_HELP = "Give the time as 2026-12-31 14:30."
NOT_HERE = "The person must be here, as an inpatient, a day case or an emergency."


class NursingError(Exception):
    pass


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


# ----------------------------------------------------------------------------------------------------------------------------- the score
def _band(value, edges):
    """The score for a reading: `edges` is a list of (highest value that earns this score, score), in rising order; anything above the last gets its score."""
    for top, score in edges[:-1]:
        if value <= top:
            return score
    return edges[-1][1]


def _spo2(spo2, on_oxygen, scale):
    if scale == 1:
        return _band(spo2, [(91, 3), (93, 2), (95, 1), (None, 0)])
    if spo2 <= 87:
        return _band(spo2, [(83, 3), (85, 2), (87, 1), (None, 1)])
    if spo2 <= 92 or not on_oxygen:
        return 0
    return _band(spo2, [(94, 1), (96, 2), (None, 3)])


def news2(resp, spo2, on_oxygen, systolic, pulse, consciousness, temp_tenths, spo2_scale=1):
    """The NEWS2 total, the risk level and the score of each part. Total 7 or more is high, 5 or 6 medium, a 3 in any one part is low to medium,
    anything else is low."""
    parts = {"resp": _band(resp, [(8, 3), (11, 1), (20, 0), (24, 2), (None, 3)]),
             "spo2": _spo2(spo2, on_oxygen, spo2_scale),
             "oxygen": 2 if on_oxygen else 0,
             "systolic": _band(systolic, [(90, 3), (100, 2), (110, 1), (219, 0), (None, 3)]),
             "pulse": _band(pulse, [(40, 3), (50, 1), (90, 0), (110, 1), (130, 2), (None, 3)]),
             "consciousness": 0 if consciousness == "alert" else 3,
             "temperature": _band(temp_tenths, [(350, 3), (360, 1), (380, 0), (390, 1), (None, 2)])}
    total = sum(parts.values())
    level = "high" if total >= 7 else "medium" if total >= 5 else "low_medium" if 3 in parts.values() else "low"
    return total, level, parts


def due_minutes(score, level):
    """How long after a set the next is due: the longest gap the NEWS2 monitoring frequency allows. 0 means continuous monitoring."""
    if level == "high":
        return 0
    if level in ("low_medium", "medium"):
        return 60
    return 720 if score == 0 else 360


# ----------------------------------------------------------------------------------------------------------------------------- checks
def _whole(value, low, high):
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def _tenths(value):
    """A temperature typed as 36.8 (a number or text) as tenths of a degree, or None when it is not a plain number with at most one decimal."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    text = (value.strip() if isinstance(value, str) else repr(value))
    if not re.fullmatch(r"[0-9]{1,3}(\.[0-9]+)?", text):
        return None
    tenths = Decimal(text) * 10
    if tenths != tenths.to_integral_value() or not 300 <= tenths <= 450:
        return None
    return int(tenths)


def _time(text):
    """A time typed as 2026-12-31 14:30 (the browser's 2026-12-31T14:30 too). Anything looser is refused."""
    if not isinstance(text, str):
        raise NursingError(TIME_HELP)
    text = text.strip().replace("T", " ")
    try:
        when = parse_dt(text)
    except ValueError:
        raise NursingError(TIME_HELP)
    if to_str(when) != text:
        raise NursingError(TIME_HELP)
    return when


def _person(db, clinic, pid):
    person = P.get(db, clinic["id"], pid) if isinstance(pid, int) and not isinstance(pid, bool) else None
    if not person:
        raise NursingError("That person was not found.")
    if person["anonymised_on"]:
        raise NursingError("That person has been anonymised.")
    return person


def _adult(person, today):
    try:
        born = parse_date(person["dob"])
    except (TypeError, ValueError):
        return True                                          # no usable date of birth: the clinic cannot tell, so it does not refuse
    years = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    return years >= MIN_AGE


is_adult = _adult                                            # 0.92: the chairside vital signs page asks the same question


def _here(db, cid, pid):
    """The visit that is going on and lets nursing be recorded, the latest if there are several."""
    marks = ",".join("?" for _ in BED_TYPES)
    row = db.execute(f"""SELECT * FROM visits WHERE clinic_id = ? AND patient_id = ? AND status = 'in' AND visit_type IN ({marks})
                         ORDER BY arrived_at DESC, id DESC LIMIT 1""", (cid, pid, *BED_TYPES)).fetchone()
    if not row:
        raise NursingError(NOT_HERE)
    return row


def _text(value, limit, empty, long):
    value = value.strip() if isinstance(value, str) else ""
    if not value:
        raise NursingError(empty)
    if len(value) > limit:
        raise NursingError(long)
    return value


def _code(value, table, message):
    if not isinstance(value, str) or value not in table:
        raise NursingError(message)
    return value


# ----------------------------------------------------------------------------------------------------------------------------- observations
def record_observation(db, clinic, user, pid, resp, spo2, systolic, pulse, consciousness, temp_c, on_oxygen=False, spo2_scale=1, diastolic=None, pain=None,
                       at=None, now=None):
    """Record one set of readings for a person who is here. Returns its id. Nothing is stored when it is refused."""
    cid, now = clinic["id"], _now(clinic, now)
    person = _person(db, clinic, pid)
    if not _adult(person, now.date()):
        raise NursingError("Early warning scores here are for adults. Observations for people under 16 are not supported yet.")
    visit = _here(db, cid, pid)
    if not _whole(resp, 1, 80):
        raise NursingError("Give the breathing rate as a whole number from 1 to 80 breaths a minute.")
    if not _whole(spo2, 50, 100):
        raise NursingError("Give the oxygen level as a whole number from 50 to 100.")
    if not _whole(spo2_scale, 1, 2):
        raise NursingError("Pick oxygen scale 1 or 2.")
    if not isinstance(on_oxygen, bool):
        raise NursingError("Say whether the person is on oxygen.")
    if not _whole(systolic, 40, 300):
        raise NursingError("Give the top blood pressure as a whole number from 40 to 300.")
    if diastolic is not None and not (_whole(diastolic, 20, 200) and diastolic < systolic):
        raise NursingError("Give the lower blood pressure as a whole number from 20 to 200, below the top number.")
    if not _whole(pulse, 20, 300):
        raise NursingError("Give the pulse as a whole number from 20 to 300 beats a minute.")
    consciousness = _code(consciousness, CONSCIOUSNESS, "Pick how awake the person is, from the list.")
    tenths = _tenths(temp_c)
    if tenths is None:
        raise NursingError("Give the temperature in degrees Celsius with at most one decimal, from 30.0 to 45.0.")
    if pain is not None and not _whole(pain, 0, 10):
        raise NursingError("Give the pain score as a whole number from 0 to 10.")
    when = now if at in (None, "") else _time(at)
    if when < parse_dt(visit["arrived_at"]):
        raise NursingError("The time cannot be before the person arrived.")
    if when > now:
        raise NursingError("The time cannot be in the future.")
    score, level, _ = news2(resp, spo2, on_oxygen, systolic, pulse, consciousness, tenths, spo2_scale)
    oid = db.execute("""INSERT INTO nursing_observations(clinic_id, patient_id, visit_id, taken_at, resp_rate, spo2, spo2_scale, on_oxygen, systolic, diastolic,
                        pulse, consciousness, temp_tenths, pain_score, news_score, news_level, recorded_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, pid, visit["id"], to_str(when), resp, spo2, spo2_scale, 1 if on_oxygen else 0, systolic, diastolic, pulse, consciousness, tenths,
                      pain, score, level, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "nursing.observe", "nursing_observation", oid, level)
    return oid


def _find(db, clinic, table, row_id, missing):
    row = db.execute(f"SELECT * FROM {table} WHERE id = ? AND clinic_id = ?", (row_id, clinic["id"])).fetchone() \
        if isinstance(row_id, int) and not isinstance(row_id, bool) else None
    if not row:
        raise NursingError(missing)
    return row


def _strike(db, clinic, user, table, row_id, reason, now, missing, done, action, object_type):
    """Strike a set or note out. Only the person who recorded it, a dentist or a manager may. The row is kept."""
    now = _now(clinic, now)
    row = _find(db, clinic, table, row_id, missing)
    if row["void_reason"]:
        raise NursingError(done)
    if row["recorded_by"] != user["id"] and not permissions.can_sign(user):
        raise NursingError("Only the person who recorded it, a dentist or a manager can strike it out.")
    reason = _code(reason, STRIKE_REASONS, "Pick why it is struck out, from the list.")
    n = db.execute(f"UPDATE {table} SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ? AND void_reason = ''",
                   (reason, to_str(now), user["id"], row_id, clinic["id"])).rowcount
    if n != 1:
        raise NursingError("That has just changed. Look at it again.")
    audit.log(db, clinic["id"], user["id"], action, object_type, row_id, reason)


def strike_observation(db, clinic, user, oid, reason, now=None):
    _strike(db, clinic, user, "nursing_observations", oid, reason, now, "That observation was not found.", "That observation is already struck out.",
            "nursing.strike_observation", "nursing_observation")


def respond(db, clinic, user, oid, response, at=None, now=None):
    """Record the response to a set that is not low risk (who was told, or what was called). Once only."""
    cid, now = clinic["id"], _now(clinic, now)
    row = _find(db, clinic, "nursing_observations", oid, "That observation was not found.")
    if row["void_reason"]:
        raise NursingError("That observation was struck out.")
    if row["news_level"] == "low":
        raise NursingError("A low score needs no response.")
    if row["response"]:
        raise NursingError("A response is already recorded for that observation.")
    response = _code(response, RESPONSES, "Pick the response, from the list.")
    when = now if at in (None, "") else _time(at)
    if when < parse_dt(row["taken_at"]):
        raise NursingError("The time cannot be before the observation.")
    if when > now:
        raise NursingError("The time cannot be in the future.")
    n = db.execute("""UPDATE nursing_observations SET response = ?, responded_at = ?, responded_by = ?
                      WHERE id = ? AND clinic_id = ? AND response = '' AND void_reason = ''""", (response, to_str(when), user["id"], oid, cid)).rowcount
    if n != 1:
        raise NursingError("That has just changed. Look at it again.")
    audit.log(db, cid, user["id"], "nursing.respond", "nursing_observation", oid, response)


# ----------------------------------------------------------------------------------------------------------------------------- notes and care plan
def add_note(db, clinic, user, pid, kind, body, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _person(db, clinic, pid)
    visit = _here(db, cid, pid)
    kind = _code(kind, NOTE_KINDS, "Pick the kind of note, from the list.")
    body = _text(body, MAX_NOTE, "Write the note.", "Keep the note to 1000 characters or fewer.")
    nid = db.execute("INSERT INTO nursing_notes(clinic_id, patient_id, visit_id, kind, body, noted_at, recorded_by) VALUES (?,?,?,?,?,?,?)",
                     (cid, pid, visit["id"], kind, body, to_str(now), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "nursing.note", "nursing_note", nid, kind)
    return nid


def strike_note(db, clinic, user, nid, reason, now=None):
    _strike(db, clinic, user, "nursing_notes", nid, reason, now, "That note was not found.", "That note is already struck out.",
            "nursing.strike_note", "nursing_note")


def add_care_item(db, clinic, user, pid, need, instruction, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _person(db, clinic, pid)
    visit = _here(db, cid, pid)
    need = _code(need, NEEDS, "Pick the need, from the list.")
    instruction = _text(instruction, MAX_INSTRUCTION, "Write the instruction.", "Keep the instruction to 300 characters or fewer.")
    iid = db.execute("""INSERT INTO nursing_care_items(clinic_id, patient_id, visit_id, need, instruction, started_at, started_by) VALUES (?,?,?,?,?,?,?)""",
                     (cid, pid, visit["id"], need, instruction, to_str(now), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "nursing.care_add", "nursing_care_item", iid, need)
    return iid


def stop_care_item(db, clinic, user, iid, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    row = _find(db, clinic, "nursing_care_items", iid, "That care item was not found.")
    if row["status"] != "active":
        raise NursingError("That care item is already stopped.")
    stopped = max(to_str(now), row["started_at"])
    n = db.execute("UPDATE nursing_care_items SET status = 'stopped', stopped_at = ?, stopped_by = ? WHERE id = ? AND clinic_id = ? AND status = 'active'",
                   (stopped, user["id"], iid, cid)).rowcount
    if n != 1:
        raise NursingError("That has just changed. Look at it again.")
    audit.log(db, cid, user["id"], "nursing.care_stop", "nursing_care_item", iid, row["need"])


# ----------------------------------------------------------------------------------------------------------------------------- fluid balance (0.111)
def record_fluid(db, clinic, user, pid, direction, route, ml, at=None, now=None):
    """Record one amount in or out, in whole millilitres, for a person who is here. Returns its id."""
    cid, now = clinic["id"], _now(clinic, now)
    _person(db, clinic, pid)
    visit = _here(db, cid, pid)
    if direction not in ("in", "out"):
        raise NursingError("Say whether the fluid went in or came out.")
    route = _code(route, FLUID_IN if direction == "in" else FLUID_OUT, "Pick the route, from the list.")
    if not _whole(ml, 1, MAX_ML):
        raise NursingError("Give the amount as a whole number of millilitres, from 1 to 5000.")
    when = now if at in (None, "") else _time(at)
    if when < parse_dt(visit["arrived_at"]):
        raise NursingError("The time cannot be before the person arrived.")
    if when > now:
        raise NursingError("The time cannot be in the future.")
    fid = db.execute("""INSERT INTO nursing_fluids(clinic_id, patient_id, visit_id, direction, route, ml, measured_at, recorded_by)
                        VALUES (?,?,?,?,?,?,?,?)""", (cid, pid, visit["id"], direction, route, ml, to_str(when), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "nursing.fluid", "nursing_fluid", fid, f"{direction}:{route}")
    return fid


def strike_fluid(db, clinic, user, fid, reason, now=None):
    _strike(db, clinic, user, "nursing_fluids", fid, reason, now, "That fluid entry was not found.", "That fluid entry is already struck out.",
            "nursing.strike_fluid", "nursing_fluid")


def _totals(rows):
    """Millilitres in, out and the balance (in minus out), with a total per route."""
    t = {"in": 0, "out": 0, "routes": {}}
    for r in rows:
        t[r["direction"]] += r["ml"]
        t["routes"][r["route"]] = t["routes"].get(r["route"], 0) + r["ml"]
    t["balance"] = t["in"] - t["out"]
    t["entries"] = len(rows)
    return t


def fluid_balance(db, cid, visit_id, now):
    """A visit's fluid balance: each day (midnight to midnight, clinic time) with its totals, newest first; the last 24 hours; the running balance
    since the person arrived; and when urine was last recorded. Struck-out entries do not count."""
    rows = [dict(r) for r in db.execute("""SELECT direction, route, ml, measured_at FROM nursing_fluids WHERE clinic_id = ? AND visit_id = ? AND void_reason = ''
                                           ORDER BY measured_at, id""", (cid, visit_id)).fetchall()]
    by_day = {}
    for r in rows:
        by_day.setdefault(r["measured_at"][:10], []).append(r)
    days = [dict(_totals(v), day=k) for k, v in sorted(by_day.items(), reverse=True)]
    since = to_str(now - timedelta(hours=24))
    last_24 = _totals([r for r in rows if since < r["measured_at"] <= to_str(now)])
    urine = [r["measured_at"] for r in rows if r["route"] == "urine"]
    last_urine = urine[-1] if urine else None
    hours = int((now - parse_dt(last_urine)).total_seconds() // 3600) if last_urine else None
    return {"days": days, "last_24": last_24, "since_arrival": _totals(rows), "last_urine": last_urine, "hours_since_urine": hours,
            "today": next((d for d in days if d["day"] == now.date().isoformat()), _totals([]))}


def end_visit(db, cid, visit_id, ended_at):
    """A visit has ended: its care items end with it, at the time the person left (never before the item started)."""
    db.execute("""UPDATE nursing_care_items SET status = 'stopped', stopped_at = CASE WHEN started_at > ? THEN started_at ELSE ? END
                  WHERE clinic_id = ? AND visit_id = ? AND status = 'active'""", (ended_at, ended_at, cid, visit_id))


# ----------------------------------------------------------------------------------------------------------------------------- what to show
def _observation(row):
    r = dict(row)
    r["struck"] = bool(r["void_reason"])
    r["temp_c"] = f"{r['temp_tenths'] // 10}.{r['temp_tenths'] % 10}"
    return r


def _latest(db, cid, visit_id):
    """The latest set of a visit that has not been struck out (by the time it was taken)."""
    row = db.execute("""SELECT * FROM nursing_observations WHERE clinic_id = ? AND visit_id = ? AND void_reason = ''
                        ORDER BY taken_at DESC, id DESC LIMIT 1""", (cid, visit_id)).fetchone()
    return _observation(row) if row else None


def _due(visit, latest, now):
    """When the next set is due and whether it is overdue. Before the first set, one is due an hour after the person arrived."""
    if latest is None:
        due, first = parse_dt(visit["arrived_at"]) + timedelta(minutes=FIRST_SET_MINUTES), True
    else:
        minutes, first = due_minutes(latest["news_score"], latest["news_level"]), False
        if minutes == 0:
            return {"state": "continuous", "due_at": latest["taken_at"], "minutes_over": 0, "first": False}
        due = parse_dt(latest["taken_at"]) + timedelta(minutes=minutes)
    over = int((now - due).total_seconds() // 60) if now > due else 0
    return {"state": "overdue" if over > 0 else "ok", "due_at": to_str(due), "minutes_over": over, "first": first}


def _needs_response(latest):
    return bool(latest) and latest["news_level"] != "low" and not latest["response"]


def for_patient(db, clinic, pid, now=None):
    """One person's nursing page: the visit that is going on (if any), the latest set and when the next is due, and every set, note and care item."""
    cid, now = clinic["id"], _now(clinic, now)
    marks = ",".join("?" for _ in BED_TYPES)
    visit = db.execute(f"""SELECT * FROM visits WHERE clinic_id = ? AND patient_id = ? AND status = 'in' AND visit_type IN ({marks})
                           ORDER BY arrived_at DESC, id DESC LIMIT 1""", (cid, pid, *BED_TYPES)).fetchone()
    latest = _latest(db, cid, visit["id"]) if visit else None
    due = _due(visit, latest, now) if visit else {"state": "not_here", "due_at": None, "minutes_over": 0, "first": False}
    observations = [_observation(r) for r in db.execute(
        """SELECT o.*, ru.display_name AS recorded_name, pu.display_name AS responded_name FROM nursing_observations o
           LEFT JOIN users ru ON ru.id = o.recorded_by LEFT JOIN users pu ON pu.id = o.responded_by
           WHERE o.clinic_id = ? AND o.patient_id = ? ORDER BY o.taken_at DESC, o.id DESC LIMIT ?""", (cid, pid, LIST_LIMIT)).fetchall()]
    notes = [dict(r, struck=bool(r["void_reason"])) for r in db.execute(
        """SELECT n.*, ru.display_name AS recorded_name FROM nursing_notes n LEFT JOIN users ru ON ru.id = n.recorded_by
           WHERE n.clinic_id = ? AND n.patient_id = ? ORDER BY n.noted_at DESC, n.id DESC LIMIT ?""", (cid, pid, LIST_LIMIT)).fetchall()]
    items = [dict(r) for r in db.execute(
        """SELECT c.*, ru.display_name AS recorded_name FROM nursing_care_items c LEFT JOIN users ru ON ru.id = c.started_by
           WHERE c.clinic_id = ? AND c.patient_id = ?
           ORDER BY CASE c.status WHEN 'active' THEN 0 ELSE 1 END, c.started_at, c.id LIMIT ?""", (cid, pid, LIST_LIMIT)).fetchall()]
    fluids = [dict(r, struck=bool(r["void_reason"])) for r in db.execute(
        """SELECT f.*, ru.display_name AS recorded_name FROM nursing_fluids f LEFT JOIN users ru ON ru.id = f.recorded_by
           WHERE f.clinic_id = ? AND f.patient_id = ? ORDER BY f.measured_at DESC, f.id DESC LIMIT ?""", (cid, pid, LIST_LIMIT)).fetchall()]
    balance = fluid_balance(db, cid, visit["id"], now) if visit else None
    return {"here": dict(visit) if visit else None, "latest": latest, "due": due, "needs_response": _needs_response(latest), "observations": observations,
            "notes": notes, "care_items": items, "fluids": fluids, "balance": balance}


def board(db, clinic, ward_id=None, now=None):
    """Everyone in a bed (the whole clinic, or one ward), by ward and bed, with their latest score, when the next set is due, whether a response is
    still needed, their care items and the latest handover note."""
    cid, now = clinic["id"], _now(clinic, now)
    ward = None
    if ward_id is not None:
        ward = W.get_ward(db, cid, ward_id) if isinstance(ward_id, int) and not isinstance(ward_id, bool) else None
        if not ward:
            raise NursingError("That ward was not found.")
    sql = """SELECT s.id AS stay_id, s.started_at AS stay_started, b.id AS bed_id, b.label AS bed, w.id AS ward_id, w.name AS ward, v.id AS visit_id,
                    v.visit_type, v.reason, v.arrived_at, p.id AS patient_id, p.first_name, p.last_name
             FROM bed_stays s JOIN beds b ON b.id = s.bed_id AND b.clinic_id = s.clinic_id JOIN wards w ON w.id = b.ward_id AND w.clinic_id = s.clinic_id
             JOIN visits v ON v.id = s.visit_id AND v.clinic_id = s.clinic_id JOIN patients p ON p.id = v.patient_id AND p.clinic_id = s.clinic_id
             WHERE s.clinic_id = ? AND s.ended_at IS NULL AND v.status = 'in'"""
    args = [cid]
    if ward:
        sql += " AND w.id = ?"
        args.append(ward["id"])
    rows, counts = [], {"beds": 0, "overdue": 0, "needs_response": 0, "high": 0}
    for r in db.execute(sql + " ORDER BY lower(w.name), lower(b.label), s.id", args).fetchall():
        latest = _latest(db, cid, r["visit_id"])
        due = _due(r, latest, now)
        needs = _needs_response(latest)
        care = [dict(i) for i in db.execute("""SELECT need, instruction FROM nursing_care_items WHERE clinic_id = ? AND visit_id = ? AND status = 'active'
                                              ORDER BY started_at, id""", (cid, r["visit_id"])).fetchall()]
        hand = db.execute("""SELECT body, noted_at FROM nursing_notes WHERE clinic_id = ? AND visit_id = ? AND kind = 'handover' AND void_reason = ''
                             ORDER BY noted_at DESC, id DESC LIMIT 1""", (cid, r["visit_id"])).fetchone()
        rows.append({"stay_id": r["stay_id"], "ward_id": r["ward_id"], "ward": r["ward"], "bed_id": r["bed_id"], "bed": r["bed"], "patient_id": r["patient_id"],
                     "name": f"{r['first_name']} {r['last_name']}", "visit_id": r["visit_id"], "visit_type": r["visit_type"], "reason": r["reason"],
                     "latest": latest, "needs_response": needs, "care_items": care, "handover": dict(hand) if hand else None,
                     "fluids": fluid_balance(db, cid, r["visit_id"], now), **due})
        counts["beds"] += 1
        counts["overdue"] += due["state"] == "overdue"
        counts["needs_response"] += needs
        counts["high"] += bool(latest) and latest["news_level"] == "high"
    wards = [dict(w) for w in db.execute("SELECT id, name FROM wards WHERE clinic_id = ? ORDER BY lower(name), id", (cid,)).fetchall()]
    return {"rows": rows, "counts": counts, "wards": wards, "ward": dict(ward) if ward else None, "now": to_str(now)}


# ----------------------------------------------------------------------------------------------------------------------------- the report
def _day(text):
    try:
        day = parse_date(text) if isinstance(text, str) else None
    except ValueError:
        day = None
    if day is None or day.isoformat() != text:
        raise NursingError("Give both dates as 2026-12-31.")
    return day


def _pct(part, whole):
    return round(part * 100.0 / whole, 1) if whole else None


def report(db, clinic, start, end):
    """Figures for every set, note and care item from the first day to the last day, both included."""
    cid = clinic["id"]
    first, last = _day(start), _day(end)
    if first > last:
        raise NursingError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise NursingError("Pick a range of one year or less.")
    rows = db.execute("SELECT * FROM nursing_observations WHERE clinic_id = ? AND substr(taken_at, 1, 10) BETWEEN ? AND ?", (cid, start, end)).fetchall()
    kept = [r for r in rows if not r["void_reason"]]
    levels = {code: 0 for code in LEVELS}
    answers = {code: 0 for code in RESPONSES}
    needing = [r for r in kept if r["news_level"] != "low"]
    responded = [r for r in needing if r["response"]]
    for r in kept:
        levels[r["news_level"]] += 1
    for r in responded:
        answers[r["response"]] += 1
    waits = [(parse_dt(r["responded_at"]) - parse_dt(r["taken_at"])).total_seconds() / 60 for r in responded]
    notes = db.execute("SELECT COUNT(*) FROM nursing_notes WHERE clinic_id = ? AND void_reason = '' AND substr(noted_at, 1, 10) BETWEEN ? AND ?",
                       (cid, start, end)).fetchone()[0]
    care = db.execute("SELECT COUNT(*) FROM nursing_care_items WHERE clinic_id = ? AND substr(started_at, 1, 10) BETWEEN ? AND ?", (cid, start, end)).fetchone()[0]
    return {"start": start, "end": end, "sets": len(kept), "struck": len(rows) - len(kept), "people": len({r["patient_id"] for r in kept}), "by_level": levels,
            "needing_response": len(needing), "responded": len(responded), "responded_pct": _pct(len(responded), len(needing)),
            "avg_response_minutes": round(sum(waits) / len(waits), 1) if waits else None, "by_response": answers, "notes": notes, "care_added": care}
