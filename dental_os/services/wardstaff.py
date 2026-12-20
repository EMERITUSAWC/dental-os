"""Ward staffing (version 0.186).

A manager puts members of staff on a ward for a shift, from a start to an end, in a role: nurse, midwife, nursing assistant, doctor or other.
A person is on one shift at a time, a shift lasts at most 16 hours, and shifts can be planned up to 62 days ahead. A shift can be cancelled with
a reason and is kept.

Registered nurses and midwives are counted against the clinic's own targets for each ward: the most patients for each registered nurse or
midwife on duty, and the fewest registered staff on duty. No numbers are built in: safe staffing levels are set by each country, hospital and
ward. Without a target, nothing is flagged.

The staffing board shows, for each ward in use, the patients in its beds now, who is on duty now, the patients per registered member of staff,
and a flag when the ward has fewer registered staff than its minimum, or more patients per registered member than its target (or patients and
no registered staff at all). The report gives, for each ward and each day in a range, the staffed hours by role.

Shifts are staff data, not patient data. The audit trail says what happened and the role or reason, never anything typed."""
from datetime import timedelta

from . import audit
from .billing import _begin
from .timeutil import now_local, parse_date, parse_dt, to_str

ROLES = {"nurse": "Nurse", "midwife": "Midwife", "nursing_assistant": "Nursing assistant", "doctor": "Doctor", "other": "Other"}
REGISTERED = ("nurse", "midwife")
CANCEL_REASONS = {"sick": "Off sick", "leave": "On leave", "moved": "Moved to another ward", "not_needed": "Not needed", "other": "Other"}
MAX_HOURS, MAX_AHEAD_DAYS, MAX_TARGET, MAX_DAYS = 16, 62, 50, 366
TIME_HELP = "Give the time as 2026-12-31 14:30."


class StaffError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _manager(user):
    if not user or user["role"] != "manager":
        raise StaffError("Only a manager can plan ward staffing.")


def _time(text):
    if not isinstance(text, str):
        raise StaffError(TIME_HELP)
    text = text.strip().replace("T", " ")
    try:
        when = parse_dt(text)
    except ValueError:
        raise StaffError(TIME_HELP)
    if to_str(when) != text:
        raise StaffError(TIME_HELP)
    return when


def _ward(db, cid, ward_id):
    row = db.execute("SELECT * FROM wards WHERE id = ? AND clinic_id = ?", (ward_id, cid)).fetchone() if _id(ward_id) else None
    if not row:
        raise StaffError("That ward was not found.")
    return row


def get(db, cid, shift_id):
    return db.execute("SELECT * FROM ward_shifts WHERE id = ? AND clinic_id = ?", (shift_id, cid)).fetchone() if _id(shift_id) else None


def add_shift(db, clinic, user, ward_id, staff_id, role, starts, ends, now=None):
    """Put a member of staff on a ward from `starts` to `ends` in a role. Returns the shift's id."""
    cid, now = clinic["id"], _now(clinic, now)
    _manager(user)
    ward = _ward(db, cid, ward_id)
    staff = db.execute("SELECT * FROM users WHERE id = ? AND clinic_id = ? AND active = 1", (staff_id, cid)).fetchone() if _id(staff_id) else None
    if not staff:
        raise StaffError("Pick a member of staff of this clinic.")
    if not isinstance(role, str) or role not in ROLES:
        raise StaffError("Pick the role from the list.")
    first, last = _time(starts), _time(ends)
    if last <= first:
        raise StaffError("A shift ends after it starts.")
    if last - first > timedelta(hours=MAX_HOURS):
        raise StaffError("A shift can last at most 16 hours.")
    if first > now + timedelta(days=MAX_AHEAD_DAYS):
        raise StaffError("Shifts can be planned up to 62 days ahead.")
    if db.execute("""SELECT 1 FROM ward_shifts WHERE clinic_id = ? AND user_id = ? AND cancel_reason = '' AND starts_at < ? AND ends_at > ?""",
                  (cid, staff["id"], to_str(last), to_str(first))).fetchone():
        raise StaffError("That person is already on a shift at that time.")
    _begin(db)
    sid = db.execute("""INSERT INTO ward_shifts(clinic_id, ward_id, user_id, role, starts_at, ends_at, created_by) VALUES (?,?,?,?,?,?,?)""",
                     (cid, ward["id"], staff["id"], role, to_str(first), to_str(last), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "wardstaff.shift", "ward", ward["id"], role)
    return sid


def cancel_shift(db, clinic, user, shift_id, reason, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _manager(user)
    row = get(db, cid, shift_id)
    if not row:
        raise StaffError("That shift was not found.")
    if row["cancel_reason"]:
        raise StaffError("That shift is already cancelled.")
    if not isinstance(reason, str) or reason not in CANCEL_REASONS:
        raise StaffError("Pick why the shift is cancelled, from the list.")
    _begin(db)
    db.execute("UPDATE ward_shifts SET cancel_reason = ?, cancelled_at = ?, cancelled_by = ? WHERE id = ?", (reason, to_str(now), user["id"], row["id"]))
    audit.log(db, cid, user["id"], "wardstaff.cancel", "ward", row["ward_id"], reason)


def _target(text):
    text = (text or "").strip() if isinstance(text, str) or text is None else None
    if text == "":
        return None
    if text is None or not (text.isascii() and text.isdigit()) or not 1 <= int(text) <= MAX_TARGET:
        raise StaffError("Give each target as a whole number from 1 to 50, or leave it blank.")
    return int(text)


def set_targets(db, clinic, user, ward_id, max_patients, min_registered, now=None):
    """The ward's own targets: the most patients for each registered nurse or midwife, and the fewest registered staff on duty."""
    cid = clinic["id"]
    _manager(user)
    ward = _ward(db, cid, ward_id)
    most, fewest = _target(max_patients), _target(min_registered)
    _begin(db)
    if most is None and fewest is None:
        db.execute("DELETE FROM ward_staff_targets WHERE clinic_id = ? AND ward_id = ?", (cid, ward["id"]))
    else:
        db.execute("""INSERT INTO ward_staff_targets(clinic_id, ward_id, max_patients_per_registered, min_registered) VALUES (?,?,?,?)
                      ON CONFLICT(ward_id) DO UPDATE SET max_patients_per_registered = excluded.max_patients_per_registered,
                      min_registered = excluded.min_registered""", (cid, ward["id"], most, fewest))
    audit.log(db, cid, user["id"], "wardstaff.targets", "ward", ward["id"], "")


def targets(db, cid, ward_id):
    row = db.execute("SELECT * FROM ward_staff_targets WHERE clinic_id = ? AND ward_id = ?", (cid, ward_id)).fetchone()
    return (row["max_patients_per_registered"], row["min_registered"]) if row else (None, None)


def on_duty(db, cid, ward_id, at):
    return db.execute("""SELECT s.*, u.display_name FROM ward_shifts s JOIN users u ON u.id = s.user_id
                         WHERE s.clinic_id = ? AND s.ward_id = ? AND s.cancel_reason = '' AND s.starts_at <= ? AND s.ends_at > ?
                         ORDER BY u.display_name, s.id""", (cid, ward_id, to_str(at), to_str(at))).fetchall()


def board(db, clinic, now=None):
    """For each ward in use: patients in beds now, who is on duty, patients per registered member, and the flags against the targets."""
    cid, now = clinic["id"], _now(clinic, now)
    out = []
    for w in db.execute("SELECT * FROM wards WHERE clinic_id = ? AND active = 1 ORDER BY name, id", (cid,)).fetchall():
        patients = db.execute("""SELECT COUNT(*) FROM bed_stays s JOIN beds b ON b.id = s.bed_id
                                 WHERE s.clinic_id = ? AND b.ward_id = ? AND s.ended_at IS NULL""", (cid, w["id"])).fetchone()[0]
        duty = on_duty(db, cid, w["id"], now)
        registered = sum(1 for s in duty if s["role"] in REGISTERED)
        most, fewest = targets(db, cid, w["id"])
        per = round(patients / registered, 1) if registered else None
        out.append({"ward": dict(w), "patients": patients, "on_duty": duty, "registered": registered, "others": len(duty) - registered,
                    "per_registered": per, "target": most, "minimum": fewest,
                    "below_minimum": fewest is not None and registered < fewest,
                    "over_ratio": most is not None and patients > 0 and (per is None or per > most)})
    return out


def report(db, clinic, start, end):
    """For each ward and the days from the first to the last: shifts touching the range and staffed hours by role (cancelled shifts left out)."""
    cid = clinic["id"]
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise StaffError("Give both dates as 2026-12-31.")
    if first.isoformat() != start or last.isoformat() != end:
        raise StaffError("Give both dates as 2026-12-31.")
    if first > last:
        raise StaffError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise StaffError("Pick a range of one year or less.")
    lo, hi = parse_dt(start + " 00:00"), parse_dt(end + " 00:00") + timedelta(days=1)
    out = []
    for w in db.execute("SELECT * FROM wards WHERE clinic_id = ? ORDER BY name, id", (cid,)).fetchall():
        rows = db.execute("""SELECT role, starts_at, ends_at FROM ward_shifts WHERE clinic_id = ? AND ward_id = ? AND cancel_reason = ''
                             AND starts_at < ? AND ends_at > ?""", (cid, w["id"], to_str(hi), to_str(lo))).fetchall()
        hours = {k: 0 for k in ROLES}
        for r in rows:
            a, b = max(parse_dt(r["starts_at"]), lo), min(parse_dt(r["ends_at"]), hi)
            hours[r["role"]] += (b - a).total_seconds() / 3600
        out.append({"ward_id": w["id"], "name": w["name"], "shifts": len(rows), "hours": {k: round(v, 1) for k, v in hours.items()}})
    return out
