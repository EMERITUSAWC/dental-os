"""Readings for children, checked against the clinic's own limits (version 0.186).

The nursing readings (0.90) are scored with NEWS2, which is for adults, so sets for people under 16 were refused. Children's early warning
charts differ by country, by hospital and by age, so no limits are built in here. A manager sets age bands (from and to, in months, up to 16
years) and, for each band, the low and high limit of each reading, copied from the chart the clinic uses. Either limit may be left blank.

A set of readings for a person under 16 who is here (an inpatient, a day case or an emergency) is checked against the band for their age on the
day: a reading below the low limit or above the high one is flagged, and so is a person who is not alert, and a worry from staff or family. A set
with a flag needs a response, recorded once (who was told, or what was called). With no band for the age, only the last two are flagged. A wrong
set is struck out with a reason and kept. The children's board lists every child here with the latest set, its flags and whether a response is
needed.

This is a record and a prompt, not a score: what the flags mean, and what to do, is the clinician's decision. The readings are patient data
(privacy.DIRECT); the bands and limits are the clinic's own setting. Audit entries say what happened (clear or flagged, a reason or a response),
never the readings."""
from . import audit, patients as P, permissions
from .billing import _begin
from .nursing import RESPONSES, STRIKE_REASONS, NursingError, _here, _tenths, _time
from .timeutil import now_local, parse_date, parse_dt, to_str

MEASURES = {"resp": ("Breathing rate", 1, 150), "pulse": ("Pulse", 20, 300), "spo2": ("Oxygen level", 50, 100),
            "systolic": ("Top blood pressure", 30, 250), "temp": ("Temperature", 300, 450)}
MEASURE_WORDS = {k: v[0] for k, v in MEASURES.items()}
CONSCIOUSNESS = {"alert": "Alert", "voice": "Responds to voice", "pain": "Responds to pain", "unresponsive": "Unresponsive"}
FLAG_WORDS = dict(MEASURE_WORDS, consciousness="Not alert", concern="Worry from staff or family")
MAX_MONTHS, MAX_LABEL, LIST_LIMIT = 192, 40, 200
LIMIT_HELP = {"resp": "Give the breathing rate limits as whole numbers from 1 to 150.", "pulse": "Give the pulse limits as whole numbers from 20 to 300.",
              "spo2": "Give the oxygen level limits as whole numbers from 50 to 100.",
              "systolic": "Give the top blood pressure limits as whole numbers from 30 to 250."}
READING_HELP = {"resp": "Give the breathing rate as a whole number from 1 to 150.", "pulse": "Give the pulse as a whole number from 20 to 300.",
                "spo2": "Give the oxygen level as a whole number from 50 to 100.", "systolic": "Give the top blood pressure as a whole number from 30 to 250."}


class ChildObsError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _manager(user):
    if not user or user["role"] != "manager":
        raise ChildObsError("Only a manager can set the children's limits.")


# ---------------------------------------------------------------------------------------------------------------------- bands and limits
def bands(db, cid):
    return db.execute("SELECT * FROM child_obs_bands WHERE clinic_id = ? ORDER BY from_months, id", (cid,)).fetchall()


def _band(db, cid, band_id):
    row = db.execute("SELECT * FROM child_obs_bands WHERE id = ? AND clinic_id = ?", (band_id, cid)).fetchone() if _id(band_id) else None
    if not row:
        raise ChildObsError("That age band was not found.")
    return row


def _overlaps(db, cid, lo, hi, own=0):
    return db.execute("SELECT 1 FROM child_obs_bands WHERE clinic_id = ? AND active = 1 AND id != ? AND from_months < ? AND to_months > ?",
                      (cid, own, hi, lo)).fetchone() is not None


def add_band(db, clinic, user, label, from_months, to_months):
    """An age band, from `from_months` up to (not including) `to_months`. Bands in use cannot overlap."""
    cid = clinic["id"]
    _manager(user)
    label = label.strip() if isinstance(label, str) else ""
    if not label or len(label) > MAX_LABEL:
        raise ChildObsError("Give the band a name of up to 40 characters.")
    if not (_id(from_months) and _id(to_months) and 0 <= from_months < to_months <= MAX_MONTHS):
        raise ChildObsError("Give the ages in whole months, from 0 up to 192 (16 years), the first below the second.")
    if any(b["label"].lower() == label.lower() for b in bands(db, cid)):
        raise ChildObsError("A band with that name is already set up.")
    if _overlaps(db, cid, from_months, to_months):
        raise ChildObsError("That band overlaps a band already in use.")
    _begin(db)
    bid = db.execute("INSERT INTO child_obs_bands(clinic_id, label, from_months, to_months) VALUES (?,?,?,?)",
                     (cid, label, from_months, to_months)).lastrowid
    audit.log(db, cid, user["id"], "childobs.band", "child_obs_band", bid, "")
    return bid


def set_band_active(db, clinic, user, band_id, active):
    cid = clinic["id"]
    _manager(user)
    band = _band(db, cid, band_id)
    if active and _overlaps(db, cid, band["from_months"], band["to_months"], own=band["id"]):
        raise ChildObsError("That band overlaps a band already in use.")
    _begin(db)
    db.execute("UPDATE child_obs_bands SET active = ? WHERE id = ?", (1 if active else 0, band["id"]))
    audit.log(db, cid, user["id"], "childobs.band_active", "child_obs_band", band["id"], "on" if active else "off")


def _limit_value(measure, text):
    """A limit as typed (blank is None), in the stored unit (tenths of a degree for temperature)."""
    text = (text or "").strip() if isinstance(text, str) or text is None else None
    if text == "":
        return None
    _label, low, high = MEASURES[measure]
    if measure == "temp":
        value = _tenths(text) if text is not None else None
        if value is None:
            raise ChildObsError("Give the temperature limits in degrees Celsius, from 30.0 to 45.0.")
        return value
    if text is None or not (text.isascii() and text.isdigit()) or not low <= int(text) <= high:
        raise ChildObsError(LIMIT_HELP[measure])
    return int(text)


def set_limit(db, clinic, user, band_id, measure, low_text, high_text):
    """Set the low and high limit of one reading for a band. Both blank removes it."""
    cid = clinic["id"]
    _manager(user)
    band = _band(db, cid, band_id)
    if not isinstance(measure, str) or measure not in MEASURES:
        raise ChildObsError("Pick the reading from the list.")
    low, high = _limit_value(measure, low_text), _limit_value(measure, high_text)
    if low is not None and high is not None and low >= high:
        raise ChildObsError("The low limit must be below the high limit.")
    _begin(db)
    if low is None and high is None:
        db.execute("DELETE FROM child_obs_limits WHERE clinic_id = ? AND band_id = ? AND measure = ?", (cid, band["id"], measure))
    else:
        db.execute("""INSERT INTO child_obs_limits(clinic_id, band_id, measure, low, high) VALUES (?,?,?,?,?)
                      ON CONFLICT(band_id, measure) DO UPDATE SET low = excluded.low, high = excluded.high""", (cid, band["id"], measure, low, high))
    audit.log(db, cid, user["id"], "childobs.limit", "child_obs_band", band["id"], measure)


def limits(db, cid, band_id):
    return {r["measure"]: (r["low"], r["high"]) for r in db.execute("SELECT * FROM child_obs_limits WHERE clinic_id = ? AND band_id = ? ORDER BY id",
                                                                     (cid, band_id))}


def months_old(dob, on):
    born = parse_date(dob)
    return (on.year - born.year) * 12 + (on.month - born.month) - (1 if on.day < born.day else 0)


def band_for_age(db, cid, months):
    return db.execute("SELECT * FROM child_obs_bands WHERE clinic_id = ? AND active = 1 AND from_months <= ? AND to_months > ? ORDER BY id LIMIT 1",
                      (cid, months, months)).fetchone()


# ----------------------------------------------------------------------------------------------------------------------------- readings
def _whole(value, measure):
    _label, low, high = MEASURES[measure]
    if not (_id(value) and low <= value <= high):
        raise ChildObsError(READING_HELP[measure])
    return value


def record(db, clinic, user, pid, resp, pulse, spo2, temp_c, consciousness, systolic=None, on_oxygen=False, concern=False, at=None, now=None):
    """Record one set of readings for a child who is here. Returns its id."""
    cid, now = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise ChildObsError("Only clinical staff can record readings.")
    person = P.get(db, cid, pid) if _id(pid) else None
    if not person:
        raise ChildObsError("That person was not found.")
    try:
        visit = _here(db, cid, person["id"])
    except NursingError as exc:
        raise ChildObsError(str(exc))
    _whole(resp, "resp")
    _whole(pulse, "pulse")
    _whole(spo2, "spo2")
    if systolic is not None:
        _whole(systolic, "systolic")
    tenths = _tenths(temp_c)
    if tenths is None:
        raise ChildObsError("Give the temperature in degrees Celsius with at most one decimal, from 30.0 to 45.0.")
    if not isinstance(consciousness, str) or consciousness not in CONSCIOUSNESS:
        raise ChildObsError("Pick how awake the child is, from the list.")
    if not isinstance(on_oxygen, bool) or not isinstance(concern, bool):
        raise ChildObsError("Say whether the child is on oxygen and whether there is a worry.")
    try:
        when = now if at in (None, "") else _time(at)
    except NursingError as exc:
        raise ChildObsError(str(exc))
    if when > now:
        raise ChildObsError("The time cannot be in the future.")
    if when < parse_dt(visit["arrived_at"]):
        raise ChildObsError("The time cannot be before the person arrived.")
    try:
        months = months_old(person["dob"], when.date())
    except (TypeError, ValueError, AttributeError):
        raise ChildObsError("Add the date of birth first: the children's limits go by age.")
    if months >= MAX_MONTHS:
        raise ChildObsError("These readings are for people under 16. Use the nursing readings for adults.")
    band = band_for_age(db, cid, months)
    values = {"resp": resp, "pulse": pulse, "spo2": spo2, "systolic": systolic, "temp": tenths}
    flags = []
    if band:
        for measure, (low, high) in limits(db, cid, band["id"]).items():
            v = values[measure]
            if v is not None and ((low is not None and v < low) or (high is not None and v > high)):
                flags.append(measure)
        flags.sort(key=list(MEASURES).index)
    if consciousness != "alert":
        flags.append("consciousness")
    if concern:
        flags.append("concern")
    _begin(db)
    oid = db.execute("""INSERT INTO child_observations(clinic_id, patient_id, visit_id, taken_at, resp, pulse, spo2, systolic, temp_tenths, consciousness,
                        on_oxygen, concern, band_id, flags, recorded_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, person["id"], visit["id"], to_str(when), resp, pulse, spo2, systolic, tenths, consciousness, 1 if on_oxygen else 0,
                      1 if concern else 0, band["id"] if band else None, ",".join(flags), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "childobs.record", "child_observation", oid, "flagged" if flags else "clear")
    return oid


def _reading(db, cid, oid):
    row = db.execute("SELECT * FROM child_observations WHERE id = ? AND clinic_id = ?", (oid, cid)).fetchone() if _id(oid) else None
    if not row:
        raise ChildObsError("That set of readings was not found.")
    return row


def respond(db, clinic, user, oid, response, at=None, now=None):
    """Record the response to a flagged set: who was told, or what was called. Once."""
    cid, now = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise ChildObsError("Only clinical staff can record readings.")
    row = _reading(db, cid, oid)
    if row["void_reason"]:
        raise ChildObsError("That set of readings is struck out.")
    if not row["flags"]:
        raise ChildObsError("A set with nothing flagged needs no response.")
    if row["response"]:
        raise ChildObsError("A response is already recorded for that set.")
    if not isinstance(response, str) or response not in RESPONSES:
        raise ChildObsError("Pick the response, from the list.")
    try:
        when = now if at in (None, "") else _time(at)
    except NursingError as exc:
        raise ChildObsError(str(exc))
    if when < parse_dt(row["taken_at"]):
        raise ChildObsError("The time cannot be before the readings.")
    if when > now:
        raise ChildObsError("The time cannot be in the future.")
    _begin(db)
    db.execute("UPDATE child_observations SET response = ?, responded_at = ?, responded_by = ? WHERE id = ?", (response, to_str(when), user["id"], row["id"]))
    audit.log(db, cid, user["id"], "childobs.respond", "child_observation", row["id"], response)


def strike(db, clinic, user, oid, reason, now=None):
    """Strike a wrong set out. Only the person who recorded it, a dentist or a manager may. The set is kept."""
    cid, now = clinic["id"], _now(clinic, now)
    row = _reading(db, cid, oid)
    if row["void_reason"]:
        raise ChildObsError("That set of readings is already struck out.")
    if row["recorded_by"] != user["id"] and not permissions.can_sign(user):
        raise ChildObsError("Only the person who recorded it, a dentist or a manager can strike it out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise ChildObsError("Pick why it is struck out, from the list.")
    _begin(db)
    db.execute("UPDATE child_observations SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ?", (reason, to_str(now), user["id"], row["id"]))
    audit.log(db, cid, user["id"], "childobs.strike", "child_observation", row["id"], reason)


def _view(row):
    out = dict(row)
    out["flag_list"] = [f for f in (row["flags"] or "").split(",") if f]
    return out


def for_patient(db, cid, pid, limit=LIST_LIMIT):
    return [_view(r) for r in db.execute("""SELECT o.*, b.label AS band_label FROM child_observations o LEFT JOIN child_obs_bands b ON b.id = o.band_id
                                           WHERE o.clinic_id = ? AND o.patient_id = ? ORDER BY o.taken_at DESC, o.id DESC LIMIT ?""", (cid, pid, limit))]


def board(db, clinic, now=None):
    """Every child here with the latest set not struck out: minutes since, its flags, and whether a response is needed."""
    cid, now = clinic["id"], _now(clinic, now)
    rows = db.execute("""SELECT o.*, p.first_name, p.last_name FROM child_observations o JOIN patients p ON p.id = o.patient_id
                         JOIN visits v ON v.id = o.visit_id
                         WHERE o.clinic_id = ? AND o.void_reason = '' AND v.status = 'in'
                         AND o.id = (SELECT o2.id FROM child_observations o2 WHERE o2.visit_id = o.visit_id AND o2.void_reason = ''
                                     ORDER BY o2.taken_at DESC, o2.id DESC LIMIT 1)
                         ORDER BY o.taken_at, o.id""", (cid,)).fetchall()
    out = []
    for r in rows:
        row = _view(r)
        row["flags"] = row["flag_list"]
        row["minutes"] = max(0, int((now - parse_dt(r["taken_at"])).total_seconds() // 60))
        row["needs_response"] = bool(row["flag_list"]) and not r["response"]
        out.append(row)
    return out
