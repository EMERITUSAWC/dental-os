"""The WHO Labour Care Guide (version 0.143). When a woman with a pregnancy going on here is in the active first stage of labour (from 5 cm), a
labour record is started, and each set of observations is recorded against it as the Guide lays them out:

- supportive care: companion, pain relief, oral fluid (yes, no, declined) and posture (supine or mobile);
- care of the baby: baseline fetal heart rate, decelerations (none, early, late, variable), amniotic fluid, fetal position, caput and moulding;
- care of the woman: pulse, blood pressure, temperature, urine protein and acetone;
- labour progress: contractions in 10 minutes and how long they last, cervical dilatation and descent (in fifths);
- medication: oxytocin, medicine and IV fluids as written; and the assessment and plan.

A reading that meets the Guide's alert criterion is marked. The criteria are those printed on the Guide and in its user's manual (WHO, 2020):
companion, pain relief or oral fluid "no"; supine posture; fetal heart rate below 110 or 160 and above; late decelerations; thick meconium (+++)
or blood-stained fluid; occiput posterior or transverse; caput or moulding +++; 2 or fewer, or more than 5, contractions in 10 minutes; contractions
shorter than 20 or longer than 60 seconds; pulse below 60 or 120 and above; systolic below 80 or 140 and above; diastolic 90 and above; temperature
below 35.0 or 37.5 and above; urine protein or acetone ++ and above.
Labour progress is marked when the cervix has stayed at the same dilatation for the Guide's time limit: 6 hours at 5 cm, 5 at 6 cm, 3 at 7 cm, 2.5
at 8 cm and 2 at 9 cm; and the second stage when the baby is not born 3 hours after it began for a woman who has not given birth before, 2 hours
for a woman who has. The marks are early warnings: the response is the team's, written in the assessment and plan.
The birth itself is still recorded as a delivery (0.116), which ends the labour record. Audit entries say what happened and how many readings were
marked, never a reading."""
from datetime import timedelta

from . import audit, permissions
from .maternity import STRIKE_REASONS, MaternityError, _is_id, _whole, _woman, current
from .nursing import _tenths
from .timeutil import now_local, parse_dt, to_str

TIME_HELP = "Give the time as 2026-12-31 14:30."
YND = {"Y": "Yes", "N": "No", "D": "Declined"}
POSTURES = {"SP": "Supine", "MO": "Mobile"}
DECELERATIONS = {"N": "None", "E": "Early", "L": "Late", "V": "Variable"}
FLUIDS = {"I": "Membranes intact", "C": "Clear", "M+": "Meconium +", "M++": "Meconium ++", "M+++": "Thick meconium +++", "B": "Blood-stained"}
POSITIONS = {"A": "Occiput anterior", "P": "Occiput posterior", "T": "Occiput transverse"}
URINE = {"0": "Negative", "T": "Trace", "+": "+", "++": "++", "+++": "+++"}
GRADES = {0: "0", 1: "+", 2: "++", 3: "+++"}
STOP_REASONS = {"transferred": "Transferred to another facility", "not_in_labour": "Not in active labour after all", "wrong_person": "Wrong person",
                "other": "Other"}
ALERT_WORDS = {"companion": "No companion", "pain_relief": "No pain relief", "oral_fluid": "No oral fluid", "posture": "Supine",
               "fhr": "Fetal heart rate", "deceleration": "Late decelerations", "fluid": "Amniotic fluid", "position": "Fetal position",
               "caput": "Caput +++", "moulding": "Moulding +++", "pulse": "Pulse", "systolic": "Systolic blood pressure",
               "diastolic": "Diastolic blood pressure", "temp_tenths": "Temperature", "urine_protein": "Urine protein", "urine_acetone": "Urine acetone",
               "contractions": "Contractions in 10 minutes", "contraction_secs": "Length of contractions"}
CERVIX_LIMITS = {5: 360, 6: 300, 7: 180, 8: 150, 9: 120}          # minutes at the same dilatation before the alert
SECOND_STAGE = {"first_birth": 180, "given_birth_before": 120}
NOTE_MAX, DRUG_MAX = 300, 100
CODES = {"companion": YND, "pain_relief": YND, "oral_fluid": YND, "posture": POSTURES, "deceleration": DECELERATIONS, "fluid": FLUIDS,
         "position": POSITIONS, "urine_protein": URINE, "urine_acetone": URINE}
NUMBERS = {"fhr": (50, 240, "Give the fetal heart rate as a whole number from 50 to 240."),
           "caput": (0, 3, "Pick the caput, from the list."), "moulding": (0, 3, "Pick the moulding, from the list."),
           "pulse": (20, 300, "Give the pulse as a whole number from 20 to 300 beats a minute."),
           "systolic": (40, 300, "Give the top blood pressure as a whole number from 40 to 300."),
           "diastolic": (20, 200, "Give the lower blood pressure as a whole number from 20 to 200, below the top number."),
           "contractions": (0, 10, "Give the contractions in 10 minutes as a whole number from 0 to 10."),
           "contraction_secs": (0, 300, "Give how long contractions last in seconds, from 0 to 300."),
           "cervix_cm": (0, 10, "Give the cervical dilatation in centimetres, from 0 to 10."),
           "descent": (0, 5, "Give the descent in fifths, from 0 to 5.")}
TEXTS = {"oxytocin": (DRUG_MAX, "Keep the oxytocin to 100 characters or fewer."), "medicine": (DRUG_MAX, "Keep the medicine to 100 characters or fewer."),
         "iv_fluids": (DRUG_MAX, "Keep the IV fluids to 100 characters or fewer."),
         "assessment": (NOTE_MAX, "Keep the assessment to 300 characters or fewer."), "plan": (NOTE_MAX, "Keep the plan to 300 characters or fewer.")}
READINGS = tuple(CODES) + tuple(NUMBERS) + ("temp",) + tuple(TEXTS)


def _time(text, now):
    if text in (None, ""):
        return now
    text = text.strip().replace("T", " ") if isinstance(text, str) else ""
    try:
        when = parse_dt(text)
    except ValueError:
        raise MaternityError(TIME_HELP)
    if to_str(when) != text:
        raise MaternityError(TIME_HELP)
    if when > now:
        raise MaternityError("The time cannot be in the future.")
    return when


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _text(value, limit, message):
    value = value.strip() if isinstance(value, str) else ""
    if len(value) > limit:
        raise MaternityError(message)
    return value


def alerts_of(r):
    """The readings in one set of observations that meet the Guide's alert criteria, as keys of ALERT_WORDS."""
    out = [k for k in ("companion", "pain_relief", "oral_fluid") if r["get"](k) == "N"]
    checks = (("posture", r["get"]("posture") == "SP"),
              ("fhr", r["get"]("fhr") is not None and (r["get"]("fhr") < 110 or r["get"]("fhr") >= 160)),
              ("deceleration", r["get"]("deceleration") == "L"),
              ("fluid", r["get"]("fluid") in ("M+++", "B")),
              ("position", r["get"]("position") in ("P", "T")),
              ("caput", r["get"]("caput") == 3), ("moulding", r["get"]("moulding") == 3),
              ("pulse", r["get"]("pulse") is not None and (r["get"]("pulse") < 60 or r["get"]("pulse") >= 120)),
              ("systolic", r["get"]("systolic") is not None and (r["get"]("systolic") < 80 or r["get"]("systolic") >= 140)),
              ("diastolic", r["get"]("diastolic") is not None and r["get"]("diastolic") >= 90),
              ("temp_tenths", r["get"]("temp_tenths") is not None and (r["get"]("temp_tenths") < 350 or r["get"]("temp_tenths") >= 375)),
              ("urine_protein", r["get"]("urine_protein") in ("++", "+++")), ("urine_acetone", r["get"]("urine_acetone") in ("++", "+++")),
              ("contractions", r["get"]("contractions") is not None and (r["get"]("contractions") <= 2 or r["get"]("contractions") > 5)),
              ("contraction_secs", r["get"]("contraction_secs") is not None and (r["get"]("contraction_secs") < 20 or r["get"]("contraction_secs") > 60)))
    return out + [k for k, hit in checks if hit]


def _alerts(row):
    return alerts_of({"get": lambda k: row[k]})


def _labour(db, cid, labour_id):
    row = db.execute("SELECT * FROM labour_records WHERE id = ? AND clinic_id = ?", (labour_id, cid)).fetchone() if _is_id(labour_id) else None
    if not row:
        raise MaternityError("That labour record was not found.")
    return row


def _open(db, cid, row):
    """A labour record is open while it is not stopped and its pregnancy is still going on (a delivery ends the pregnancy)."""
    if row["stop_reason"]:
        return False
    preg = db.execute("SELECT status FROM pregnancies WHERE id = ? AND clinic_id = ?", (row["pregnancy_id"], cid)).fetchone()
    return bool(preg) and preg["status"] == "ongoing"


def _open_labour(db, cid, labour_id):
    row = _labour(db, cid, labour_id)
    if not _open(db, cid, row):
        raise MaternityError("That labour record is closed.")
    return row


def start(db, clinic, user, pid, active_from=None, membranes_at=None, risk_factors="", now=None):
    """Start the labour record for the woman's pregnancy going on. Returns its id."""
    cid, now = clinic["id"], _now(clinic, now)
    _woman(db, clinic, pid)
    preg = current(db, cid, pid)
    if not preg:
        raise MaternityError("No pregnancy is going on for this person. Book the pregnancy first.")
    if db.execute("SELECT 1 FROM labour_records WHERE clinic_id = ? AND pregnancy_id = ? AND stop_reason = ''", (cid, preg["id"])).fetchone():
        raise MaternityError("A labour record is already open for this pregnancy.")
    when = _time(active_from, now)
    membranes = None if membranes_at in (None, "") else _time(membranes_at, now)
    risk = _text(risk_factors, NOTE_MAX, "Keep the risk factors to 300 characters or fewer.")
    lid = db.execute("""INSERT INTO labour_records(clinic_id, patient_id, pregnancy_id, active_from, membranes_at, risk_factors, started_by)
                        VALUES (?,?,?,?,?,?,?)""", (cid, pid, preg["id"], to_str(when), to_str(membranes) if membranes else None, risk, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "labour.start", "labour_record", lid, "")
    return lid


def set_membranes(db, clinic, user, labour_id, at=None, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    row = _open_labour(db, cid, labour_id)
    if row["membranes_at"]:
        raise MaternityError("The time the membranes ruptured is already recorded.")
    when = _time(at, now)
    db.execute("UPDATE labour_records SET membranes_at = ? WHERE id = ? AND clinic_id = ?", (to_str(when), labour_id, cid))
    audit.log(db, cid, user["id"], "labour.membranes", "labour_record", labour_id, "")


def set_second_stage(db, clinic, user, labour_id, at=None, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    row = _open_labour(db, cid, labour_id)
    if row["second_stage_from"]:
        raise MaternityError("The second stage is already recorded.")
    when = _time(at, now)
    if when < parse_dt(row["active_from"]):
        raise MaternityError("The second stage cannot begin before the active first stage.")
    db.execute("UPDATE labour_records SET second_stage_from = ? WHERE id = ? AND clinic_id = ?", (to_str(when), labour_id, cid))
    audit.log(db, cid, user["id"], "labour.second_stage", "labour_record", labour_id, "")


def stop(db, clinic, user, labour_id, reason, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _open_labour(db, cid, labour_id)
    if not permissions.can_sign(user):
        raise MaternityError("Only a dentist or a manager can stop a labour record.")
    if not isinstance(reason, str) or reason not in STOP_REASONS:
        raise MaternityError("Pick why the labour record stops, from the list.")
    db.execute("UPDATE labour_records SET stopped_at = ?, stop_reason = ? WHERE id = ? AND clinic_id = ?", (to_str(now), reason, labour_id, cid))
    audit.log(db, cid, user["id"], "labour.stop", "labour_record", labour_id, reason)


def observe(db, clinic, user, labour_id, readings, at=None, now=None):
    """Record one set of observations: `readings` holds any of READINGS (the temperature as "37.4"). Returns its id."""
    cid, now = clinic["id"], _now(clinic, now)
    row = _open_labour(db, cid, labour_id)
    if not isinstance(readings, dict) or set(readings) - set(READINGS):
        raise MaternityError("Give the observations from the form.")
    when = _time(at, now)
    if when < parse_dt(row["active_from"]):
        raise MaternityError("The time cannot be before the active first stage began.")
    values = {}
    for key, table in CODES.items():
        v = readings.get(key)
        if v in (None, ""):
            values[key] = ""
        elif not isinstance(v, str) or v not in table:
            raise MaternityError("Pick each observation from its list.")
        else:
            values[key] = v
    for key, (low, high, message) in NUMBERS.items():
        v = readings.get(key)
        if v in (None, ""):
            values[key] = None
        elif not _whole(v, low, high):
            raise MaternityError(message)
        else:
            values[key] = v
    if values["diastolic"] is not None and (values["systolic"] is None or values["diastolic"] >= values["systolic"]):
        raise MaternityError(NUMBERS["diastolic"][2])
    if values["systolic"] is not None and values["diastolic"] is None:
        raise MaternityError("Give both blood pressure numbers.")
    t = readings.get("temp")
    values["temp_tenths"] = None if t in (None, "") else _tenths(t)
    if t not in (None, "") and values["temp_tenths"] is None:
        raise MaternityError("Give the temperature in degrees Celsius with at most one decimal, from 30.0 to 45.0.")
    for key, (limit, message) in TEXTS.items():
        values[key] = _text(readings.get(key), limit, message)
    if all(v in (None, "") for v in values.values()):
        raise MaternityError("Give at least one observation.")
    cols = list(values)
    oid = db.execute(f"INSERT INTO labour_observations(clinic_id, labour_id, taken_at, {', '.join(cols)}, recorded_by) VALUES (?,?,?,{','.join('?' * len(cols))},?)",
                     (cid, labour_id, to_str(when), *[values[c] for c in cols], user["id"])).lastrowid
    audit.log(db, cid, user["id"], "labour.observe", "labour_observation", oid, str(len(alerts_of({"get": values.get}))))
    return oid


def strike(db, clinic, user, obs_id, reason, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    row = db.execute("SELECT * FROM labour_observations WHERE id = ? AND clinic_id = ?", (obs_id, cid)).fetchone() if _is_id(obs_id) else None
    if not row or row["void_reason"]:
        raise MaternityError("Those observations were not found.")
    if row["recorded_by"] != user["id"] and not permissions.can_sign(user):
        raise MaternityError("Only the person who recorded it, a dentist or a manager can strike it out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise MaternityError("Pick why it is struck out, from the list.")
    db.execute("UPDATE labour_observations SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ?",
               (reason, now.date().isoformat(), user["id"], obs_id, cid))
    audit.log(db, cid, user["id"], "labour.strike", "labour_observation", obs_id, reason)


def progress(rows, now):
    """Labour progress from the standing observations in time order: the latest dilatation, since when it has been at that value, and whether the
    Guide's time limit for it has passed."""
    value, since = None, None
    for r in rows:
        cm = r["cervix_cm"]
        if cm is None:
            continue
        if value is None or cm != value:
            value, since = cm, parse_dt(r["taken_at"])
    if value is None:
        return {"cervix": None, "since": None, "alert": False, "limit": None}
    limit = CERVIX_LIMITS.get(value)
    return {"cervix": value, "since": to_str(since), "limit": limit, "alert": limit is not None and (now - since) >= timedelta(minutes=limit)}


def second_stage(record, para, now):
    if not record["second_stage_from"]:
        return {"from": None, "limit": None, "alert": False}
    limit = SECOND_STAGE["first_birth" if para == 0 else "given_birth_before"]
    return {"from": record["second_stage_from"], "limit": limit,
            "alert": (now - parse_dt(record["second_stage_from"])) >= timedelta(minutes=limit)}


def _due(record, rows, now):
    """When the next fetal heart rate is due: 30 minutes after the last in the first stage, 5 minutes in the second stage."""
    last = [r for r in rows if r["fhr"] is not None]
    base = parse_dt(last[-1]["taken_at"]) if last else parse_dt(record["active_from"])
    if record["second_stage_from"]:
        base = max(base, parse_dt(record["second_stage_from"])) if last else parse_dt(record["second_stage_from"])
    due = base + timedelta(minutes=5 if record["second_stage_from"] else 30)
    return {"fhr_due": to_str(due), "fhr_overdue": now > due}


def _view(db, cid, record, now):
    r = dict(record)
    preg = db.execute("SELECT * FROM pregnancies WHERE id = ? AND clinic_id = ?", (record["pregnancy_id"], cid)).fetchone()
    obs = []
    for o in db.execute("SELECT * FROM labour_observations WHERE clinic_id = ? AND labour_id = ? ORDER BY taken_at, id", (cid, record["id"])):
        d = dict(o)
        d["alerts"] = _alerts(o)
        d["temp"] = None if o["temp_tenths"] is None else f"{o['temp_tenths'] // 10}.{o['temp_tenths'] % 10}"
        obs.append(d)
    standing = [o for o in obs if not o["void_reason"]]
    r["open"] = _open(db, cid, record)
    r["observations"] = obs
    r["para"] = preg["para"]
    r["progress"] = progress(standing, now)
    r["second"] = second_stage(record, preg["para"], now)
    if r["second"]["from"]:
        r["progress"]["alert"] = False
    r["due"] = _due(record, standing, now) if r["open"] else None
    r["latest_alerts"] = standing[-1]["alerts"] if standing else []
    return r


def for_patient(db, clinic, pid, now=None):
    """The woman's labour records, newest first, with observations, alerts and progress; and whether a record can be started now."""
    cid, now = clinic["id"], _now(clinic, now)
    rows = [_view(db, cid, r, now) for r in db.execute("SELECT * FROM labour_records WHERE clinic_id = ? AND patient_id = ? ORDER BY id DESC", (cid, pid))]
    preg = current(db, cid, pid)
    can_start = bool(preg) and not any(r["open"] for r in rows)
    return {"rows": rows, "open": next((r for r in rows if r["open"]), None), "can_start": can_start}


def board(db, clinic, now=None):
    """Every open labour record: the latest dilatation, alerts in the latest observations, progress and second-stage alerts, and whether the fetal
    heart rate is overdue. Women with any alert first."""
    cid, now = clinic["id"], _now(clinic, now)
    out = []
    for r in db.execute("""SELECT l.*, p.first_name, p.last_name FROM labour_records l JOIN patients p ON p.id = l.patient_id AND p.clinic_id = l.clinic_id
                           JOIN pregnancies g ON g.id = l.pregnancy_id AND g.clinic_id = l.clinic_id
                           WHERE l.clinic_id = ? AND l.stop_reason = '' AND g.status = 'ongoing' ORDER BY l.active_from, l.id""", (cid,)):
        v = _view(db, cid, r, now)
        v["name"] = f"{r['first_name']} {r['last_name']}"
        v["attention"] = bool(v["latest_alerts"]) or v["progress"]["alert"] or v["second"]["alert"] or v["due"]["fhr_overdue"]
        out.append(v)
    out.sort(key=lambda v: not v["attention"])
    return out
