"""Kangaroo mother care (version 0.151).

WHO's recommendations for the care of preterm or low birth weight infants (news release, 15 November 2022) cover babies born before 37 weeks of
pregnancy or under 2.5 kg at birth, and advise skin-to-skin care (kangaroo mother care) starting immediately after birth, without any initial period
in an incubator, for as many hours as possible with a primary caregiver.

Here a live-born baby recorded with a delivery qualifies when the birth weight is under 2500 g or the gestation at birth is under 37 weeks (259
days). Each spell of skin-to-skin care is recorded with its start, its end and the carer (mother, father or someone else); one spell can be open at
a time. The board lists qualifying babies born in the last 28 days with the minutes from birth to the first spell, the hours of care in the last 24
hours and whether a spell is going on now. The report counts, for any dates, the qualifying babies, those with any care and the median minutes from
birth to the first spell. WHO sets no minimum number of hours, so none is enforced; the hours are shown so that teams can push them up."""
from datetime import timedelta

from . import audit, permissions
from .deaths import _is_id
from .maternity import MaternityError, STRIKE_REASONS
from .timeutil import now_local, parse_date, parse_dt, to_str

CARERS = {"mother": "Mother", "father": "Father", "other": "Another family member or carer"}
WEIGHT_UNDER, GESTATION_UNDER_DAYS, BOARD_DAYS = 2500, 259, 28
TIME_HELP = "Give the time as 2026-12-31 14:30."


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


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


def qualifies(weight_g, gestation_days):
    return weight_g < WEIGHT_UNDER or gestation_days < GESTATION_UNDER_DAYS


def _baby(db, cid, birth_id):
    row = db.execute("""SELECT b.*, d.delivered_at, d.gestation_days FROM births b JOIN deliveries d ON d.id = b.delivery_id AND d.clinic_id = b.clinic_id
                        WHERE b.id = ? AND b.clinic_id = ?""", (birth_id, cid)).fetchone() if _is_id(birth_id) else None
    if not row or row["outcome"] != "live" or not qualifies(row["weight_g"], row["gestation_days"]):
        raise MaternityError("That baby was not found among babies born early or small.")
    return row


def start(db, clinic, user, birth_id, carer, at_text=None, now=None):
    cid, at = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise MaternityError("Only clinical staff can record kangaroo care.")
    baby = _baby(db, cid, birth_id)
    if not isinstance(carer, str) or carer not in CARERS:
        raise MaternityError("Pick who is giving the care, from the list.")
    when = _time(at_text, at)
    if when < parse_dt(baby["delivered_at"][:16]):
        raise MaternityError("The time cannot be before the birth.")
    if db.execute("SELECT 1 FROM kmc_sessions WHERE clinic_id = ? AND birth_id = ? AND ended_at IS NULL AND void_reason = ''", (cid, birth_id)).fetchone():
        raise MaternityError("Kangaroo care is already going on for this baby. End it first.")
    last = db.execute("SELECT MAX(ended_at) FROM kmc_sessions WHERE clinic_id = ? AND birth_id = ? AND void_reason = ''", (cid, birth_id)).fetchone()[0]
    if last and to_str(when) < last:
        raise MaternityError("This spell would overlap the one before it.")
    sid = db.execute("INSERT INTO kmc_sessions(clinic_id, birth_id, started_at, carer, recorded_by) VALUES (?,?,?,?,?)",
                     (cid, birth_id, to_str(when), carer, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "kmc.start", "kmc_session", sid, carer)
    return sid


def end(db, clinic, user, session_id, at_text=None, now=None):
    cid, at = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise MaternityError("Only clinical staff can record kangaroo care.")
    row = db.execute("SELECT * FROM kmc_sessions WHERE id = ? AND clinic_id = ?", (session_id, cid)).fetchone() if _is_id(session_id) else None
    if not row or row["void_reason"]:
        raise MaternityError("That spell of care was not found.")
    if row["ended_at"]:
        raise MaternityError("That spell of care has already ended.")
    when = _time(at_text, at)
    if to_str(when) <= row["started_at"]:
        raise MaternityError("The end must be after the start.")
    db.execute("UPDATE kmc_sessions SET ended_at = ? WHERE id = ? AND clinic_id = ?", (to_str(when), session_id, cid))
    audit.log(db, cid, user["id"], "kmc.end", "kmc_session", session_id, "")


def strike(db, clinic, user, session_id, reason, now=None):
    cid, at = clinic["id"], _now(clinic, now)
    if not permissions.can_sign(user):
        raise MaternityError("Only a dentist or a manager can strike out a spell of care.")
    row = db.execute("SELECT * FROM kmc_sessions WHERE id = ? AND clinic_id = ?", (session_id, cid)).fetchone() if _is_id(session_id) else None
    if not row or row["void_reason"]:
        raise MaternityError("That spell of care was not found.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise MaternityError("Pick why it is struck out, from the list.")
    db.execute("UPDATE kmc_sessions SET void_reason = ?, voided_at = ? WHERE id = ? AND clinic_id = ?", (reason, at.date().isoformat(), session_id, cid))
    audit.log(db, cid, user["id"], "kmc.strike", "kmc_session", session_id, reason)


def _sessions(db, cid, birth_id):
    return [dict(s) for s in db.execute("SELECT * FROM kmc_sessions WHERE clinic_id = ? AND birth_id = ? ORDER BY started_at, id", (cid, birth_id))]


def _summary(baby, sessions, at):
    born = parse_dt(baby["delivered_at"][:16])
    standing = [s for s in sessions if not s["void_reason"]]
    since = at - timedelta(hours=24)
    minutes = 0
    for s in standing:
        a, b = parse_dt(s["started_at"]), parse_dt(s["ended_at"]) if s["ended_at"] else at
        lo, hi = max(a, since), min(b, at)
        if hi > lo:
            minutes += int((hi - lo).total_seconds() // 60)
    first = parse_dt(standing[0]["started_at"]) if standing else None
    return {"first_minutes": int((first - born).total_seconds() // 60) if first else None, "hours_24": round(minutes / 60, 1),
            "ongoing": next((s for s in standing if not s["ended_at"]), None), "age_days": (at.date() - born.date()).days}


def for_baby(db, clinic, birth_id, now=None):
    cid, at = clinic["id"], _now(clinic, now)
    baby = dict(_baby(db, cid, birth_id))
    sessions = _sessions(db, cid, birth_id)
    return {"baby": baby, "sessions": sessions, **_summary(baby, sessions, at)}


def _babies(db, cid, since, until):
    return db.execute("""SELECT b.*, d.delivered_at, d.gestation_days, p.first_name, p.last_name FROM births b
                         JOIN deliveries d ON d.id = b.delivery_id AND d.clinic_id = b.clinic_id
                         JOIN patients p ON p.id = b.patient_id AND p.clinic_id = b.clinic_id
                         WHERE b.clinic_id = ? AND b.outcome = 'live' AND (b.weight_g < ? OR d.gestation_days < ?) AND d.delivered_at >= ? AND d.delivered_at < ?
                         ORDER BY d.delivered_at, b.id""", (cid, WEIGHT_UNDER, GESTATION_UNDER_DAYS, since, until)).fetchall()


def board(db, clinic, now=None):
    """Babies born early or small in the last 28 days, oldest first, with the care given."""
    cid, at = clinic["id"], _now(clinic, now)
    rows = _babies(db, cid, to_str(at - timedelta(days=BOARD_DAYS)), to_str(at + timedelta(minutes=1)))
    return [dict(dict(b), mother=f"{b['first_name']} {b['last_name']}", **_summary(b, _sessions(db, cid, b["id"]), at)) for b in rows]


def report(db, clinic, start, end):
    """Babies born early or small between two dates (at most two years apart): how many, how many had any kangaroo care, and the median minutes from
    birth to the first spell."""
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise MaternityError("Give both dates as 2026-12-31.")
    if last < first:
        raise MaternityError("The end date must not be before the start date.")
    if (last - first).days > 731:
        raise MaternityError("Pick at most two years.")
    cid = clinic["id"]
    rows = _babies(db, cid, first.isoformat(), (last + timedelta(days=1)).isoformat())
    firsts = []
    for b in rows:
        s = db.execute("SELECT MIN(started_at) FROM kmc_sessions WHERE clinic_id = ? AND birth_id = ? AND void_reason = ''", (cid, b["id"])).fetchone()[0]
        if s:
            firsts.append(int((parse_dt(s) - parse_dt(b["delivered_at"][:16])).total_seconds() // 60))
    firsts.sort()
    median = None
    if firsts:
        mid = len(firsts) // 2
        median = firsts[mid] if len(firsts) % 2 else (firsts[mid - 1] + firsts[mid]) / 2
    return {"babies": len(rows), "with_care": len(firsts), "median_first": median}
