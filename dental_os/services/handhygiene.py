"""Hand hygiene observations (version 0.190).

Clinical staff observe a ward for a session, as on the WHO Hand Hygiene Observation Form, and record each opportunity: the professional
category of the health worker (nurse or midwife, auxiliary, medical doctor, other health worker), the WHO moments that apply (1 before
touching a patient, 2 before a clean or aseptic procedure, 3 after body fluid exposure risk, 4 after touching a patient, 5 after touching
patient surroundings) and the action: hand rub, hand wash or missed. Gloves are noted only when hand hygiene was missed while gloves were
worn, as on the form.

The observer or a manager closes the session; until then a mistaken opportunity can be struck out. Compliance is the actions times 100
divided by the opportunities, as the WHO form counts it, by ward and by category; for each moment the report gives the times it applied and
the actions taken.

No person cared for and no health worker is named, so this is staff practice data, not patient data. The audit trail says what happened,
with the category and action, never anything typed."""
from . import audit
from .billing import _begin
from .permissions import can_clinical
from .timeutil import now_local, parse_date, parse_dt, to_str

CATEGORIES = {"nurse_midwife": "Nurse or midwife", "auxiliary": "Auxiliary", "doctor": "Medical doctor", "other": "Other health worker"}
MOMENTS = {1: "Before touching a patient", 2: "Before a clean or aseptic procedure", 3: "After body fluid exposure risk",
           4: "After touching a patient", 5: "After touching patient surroundings"}
ACTIONS = {"rub": "Hand rub", "wash": "Hand wash", "missed": "Missed"}
MAX_DAYS = 366
TIME_HELP = "Give the time as 2026-12-31 14:30."


class HygieneError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _clinical(user):
    if not can_clinical(user):
        raise HygieneError("Only clinical staff can record hand hygiene observations.")


def get(db, cid, session_id):
    return db.execute("SELECT * FROM hh_sessions WHERE id = ? AND clinic_id = ?", (session_id, cid)).fetchone() if _id(session_id) else None


def start(db, clinic, user, ward_id, at=None, now=None):
    """Begin a session of observation on a ward. Returns its id."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    ward = db.execute("SELECT * FROM wards WHERE id = ? AND clinic_id = ?", (ward_id, cid)).fetchone() if _id(ward_id) else None
    if not ward:
        raise HygieneError("That ward was not found.")
    when = now
    if isinstance(at, str) and at.strip():
        text = at.strip().replace("T", " ")
        try:
            when = parse_dt(text)
        except ValueError:
            raise HygieneError(TIME_HELP)
        if to_str(when) != text:
            raise HygieneError(TIME_HELP)
        if when > now:
            raise HygieneError("The time cannot be in the future.")
    _begin(db)
    new = db.execute("INSERT INTO hh_sessions(clinic_id, ward_id, observed_at, observer_id) VALUES (?,?,?,?)",
                     (cid, ward["id"], to_str(when), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "hh.session", "ward", ward["id"], "")
    return new


def _open(db, cid, session_id):
    row = get(db, cid, session_id)
    if not row:
        raise HygieneError("That session was not found.")
    if row["closed_at"]:
        raise HygieneError("That session is closed.")
    return row


def close(db, clinic, user, session_id, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    row = _open(db, cid, session_id)
    if not user or (user["id"] != row["observer_id"] and user["role"] != "manager"):
        raise HygieneError("Only the observer or a manager can close the session.")
    _begin(db)
    db.execute("UPDATE hh_sessions SET closed_at = ? WHERE id = ?", (to_str(now), row["id"]))
    audit.log(db, cid, user["id"], "hh.close", "ward", row["ward_id"], "")


def record(db, clinic, user, session_id, category, moments, action, gloves, now=None):
    """One opportunity: the category of health worker, the WHO moments that apply, and the action. Returns its id."""
    cid = clinic["id"]
    _clinical(user)
    row = _open(db, cid, session_id)
    if not isinstance(category, str) or category not in CATEGORIES:
        raise HygieneError("Pick the category of health worker from the list.")
    if (not isinstance(moments, list) or not moments or not all(_id(m) and m in MOMENTS for m in moments)
            or len(set(moments)) != len(moments)):
        raise HygieneError("Tick the moments that apply, from 1 to 5.")
    if not isinstance(action, str) or action not in ACTIONS:
        raise HygieneError("Pick the action from the list: hand rub, hand wash or missed.")
    if gloves and action != "missed":
        raise HygieneError("Note gloves only when hand hygiene was missed.")
    _begin(db)
    new = db.execute("""INSERT INTO hh_opportunities(clinic_id, session_id, category, moments, action, gloves, recorded_by) VALUES (?,?,?,?,?,?,?)""",
                     (cid, row["id"], category, ",".join(str(m) for m in sorted(moments)), action, 1 if gloves else 0, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "hh.opportunity", "ward", row["ward_id"], category + "/" + action)
    return new


def strike(db, clinic, user, opportunity_id, now=None):
    cid = clinic["id"]
    _clinical(user)
    row = db.execute("SELECT * FROM hh_opportunities WHERE id = ? AND clinic_id = ?", (opportunity_id, cid)).fetchone() if _id(opportunity_id) else None
    if not row:
        raise HygieneError("That opportunity was not found.")
    if row["void_reason"]:
        raise HygieneError("That opportunity is already struck out.")
    _open(db, cid, row["session_id"])
    _begin(db)
    db.execute("UPDATE hh_opportunities SET void_reason = 'entered_in_error' WHERE id = ?", (row["id"],))
    audit.log(db, cid, user["id"], "hh.strike", "ward", None, "")


def opportunities(db, cid, session_id):
    return [dict(r, moment_list=[int(m) for m in r["moments"].split(",")]) for r in
            db.execute("SELECT * FROM hh_opportunities WHERE clinic_id = ? AND session_id = ? AND void_reason = '' ORDER BY id",
                       (cid, session_id)).fetchall()]


def sessions(db, cid, limit=50):
    return [dict(r) for r in db.execute("""SELECT s.*, w.name AS ward, u.display_name AS observer,
                                                  (SELECT COUNT(*) FROM hh_opportunities o WHERE o.session_id = s.id AND o.void_reason = '') AS count
                                           FROM hh_sessions s JOIN wards w ON w.id = s.ward_id JOIN users u ON u.id = s.observer_id
                                           WHERE s.clinic_id = ? ORDER BY s.observed_at DESC, s.id DESC LIMIT ?""", (cid, limit)).fetchall()]


def _rate(actions, opportunities):
    return round(actions * 100 / opportunities, 1) if opportunities else None


def report(db, clinic, start, end, ward_id=None):
    """Compliance from the first day to the last, for every ward or one: overall, by ward, by category, and by moment."""
    cid = clinic["id"]
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise HygieneError("Give both dates as 2026-12-31.")
    if first.isoformat() != start or last.isoformat() != end:
        raise HygieneError("Give both dates as 2026-12-31.")
    if first > last:
        raise HygieneError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise HygieneError("Pick a range of one year or less.")
    sql = """SELECT o.*, s.ward_id, w.name AS ward FROM hh_opportunities o JOIN hh_sessions s ON s.id = o.session_id JOIN wards w ON w.id = s.ward_id
             WHERE o.clinic_id = ? AND o.void_reason = '' AND substr(s.observed_at, 1, 10) BETWEEN ? AND ?"""
    args = [cid, start, end]
    if ward_id is not None:
        sql += " AND s.ward_id = ?"
        args.append(ward_id)
    rows = db.execute(sql + " ORDER BY w.name, o.id", args).fetchall()
    wards, cats, moments = {}, {}, {m: [0, 0] for m in MOMENTS}
    session_ids = set()
    for r in rows:
        done = r["action"] != "missed"
        session_ids.add(r["session_id"])
        w = wards.setdefault(r["ward_id"], {"ward_id": r["ward_id"], "name": r["ward"], "opportunities": 0, "actions": 0})
        w["opportunities"] += 1
        w["actions"] += done
        c = cats.setdefault(r["category"], {"opportunities": 0, "actions": 0})
        c["opportunities"] += 1
        c["actions"] += done
        for m in r["moments"].split(","):
            moments[int(m)][0] += 1
            moments[int(m)][1] += done
    for x in list(wards.values()) + list(cats.values()):
        x["compliance"] = _rate(x["actions"], x["opportunities"])
    total, acts = len(rows), sum(1 for r in rows if r["action"] != "missed")
    return {"start": start, "end": end, "opportunities": total, "actions": acts, "compliance": _rate(acts, total), "sessions": len(session_ids),
            "wards": list(wards.values()), "categories": cats, "moments": {m: tuple(v) for m, v in moments.items() if v[0]},
            "gloves_missed": sum(1 for r in rows if r["gloves"])}
