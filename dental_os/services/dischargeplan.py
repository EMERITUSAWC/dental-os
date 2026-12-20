"""Planning when an inpatient goes home (version 0.184).

A clinician sets the expected day of discharge for an inpatient stay that is going on. It can be changed as the stay goes on; a change needs a
reason from a short list, and every change is kept, so the clinic can see why stays run longer than planned. The first day set is kept apart.

A dentist or a manager marks the person ready to leave (clinically fit to go home). Once that is marked, every further day in a bed is a day
lost to the clinic and to someone waiting for that bed, so the board shows how many days the person has been ready.

The board lists inpatients who are here, with their bed: those whose day has passed first, then today, tomorrow, later days, and those with no
day yet. The bed board shows each person's day. The report, for inpatient stays that ended in a range, gives how many had a day, how many left
on or before the first day set, the changes by reason, and the days between being ready and leaving.

The rows hold patient data (privacy.DIRECT, the changes are its child). The audit trail says what happened and the reason code, never anything
typed."""
from datetime import datetime, timedelta

from . import audit, permissions
from .billing import _begin
from .timeutil import now_local, parse_date, parse_dt, to_str

REASONS = {"clinical": "Still needs treatment here", "tests": "Waiting for a test or result", "review": "Waiting for a review",
           "care": "Waiting for care or a place outside", "family": "Family or home not ready", "transport": "Waiting for transport", "other": "Other"}
WHEN = {"passed": "Day passed", "today": "Today", "tomorrow": "Tomorrow", "later": "Later", "none": "No day yet"}
MAX_AHEAD, MAX_DAYS = 366, 366
DAY_HELP = "Give the day as 2026-12-31."


class PlanError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _day(text):
    try:
        d = parse_date(text) if isinstance(text, str) else None
    except ValueError:
        d = None
    if d is None or d.isoformat() != text:
        raise PlanError(DAY_HELP)
    return d


def _stay(db, cid, visit_id):
    row = db.execute("SELECT * FROM visits WHERE id = ? AND clinic_id = ?", (visit_id, cid)).fetchone() if _id(visit_id) else None
    if not row:
        raise PlanError("That visit was not found.")
    if row["visit_type"] != "inpatient" or row["status"] != "in":
        raise PlanError("Pick an inpatient stay that is going on.")
    return row


def _plan(db, cid, visit_id):
    return db.execute("SELECT * FROM discharge_plans WHERE clinic_id = ? AND visit_id = ?", (cid, visit_id)).fetchone()


def set_day(db, clinic, user, visit_id, day_text, reason=None, now=None):
    """Set or change the expected day of discharge. A change needs a reason from the list."""
    cid, now = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise PlanError("Only clinical staff can set the expected day of discharge.")
    visit = _stay(db, cid, visit_id)
    day = _day(day_text)
    if day < now.date():
        raise PlanError("That day has passed.")
    if (day - now.date()).days > MAX_AHEAD:
        raise PlanError("Pick a day within a year.")
    plan = _plan(db, cid, visit["id"])
    if plan and plan["day"] == day.isoformat():
        raise PlanError("That is already the expected day.")
    if plan and plan["day"] and (not isinstance(reason, str) or reason not in REASONS):
        raise PlanError("Pick why the day changed, from the list.")
    _begin(db)
    if plan:
        db.execute("UPDATE discharge_plans SET day = ?, first_day = COALESCE(first_day, ?) WHERE id = ?", (day.isoformat(), day.isoformat(), plan["id"]))
        pid, old, why = plan["id"], plan["day"], (reason if plan["day"] else "")
    else:
        pid = db.execute("""INSERT INTO discharge_plans(clinic_id, patient_id, visit_id, first_day, day) VALUES (?,?,?,?,?)""",
                         (cid, visit["patient_id"], visit["id"], day.isoformat(), day.isoformat())).lastrowid
        old, why = None, ""
    db.execute("""INSERT INTO discharge_plan_changes(clinic_id, plan_id, old_day, new_day, reason, changed_at, changed_by) VALUES (?,?,?,?,?,?,?)""",
               (cid, pid, old, day.isoformat(), why, to_str(now), user["id"]))
    audit.log(db, cid, user["id"], "discharge.expected_day", "visit", visit["id"], why)


def mark_ready(db, clinic, user, visit_id, at=None, now=None):
    """Mark the person ready to leave, from the time given (now when blank). Once."""
    cid, now = clinic["id"], _now(clinic, now)
    if not permissions.can_sign(user):
        raise PlanError("Only a dentist or a manager can mark a person ready to leave.")
    visit = _stay(db, cid, visit_id)
    if at in (None, ""):
        when = now
    else:
        try:
            when = parse_dt(str(at).strip().replace("T", " ")[:16]) if isinstance(at, str) else None
        except ValueError:
            when = None
        if when is None:
            raise PlanError("Give the time as 2026-12-31 14:30.")
    if when > now:
        raise PlanError("The time cannot be in the future.")
    if when < parse_dt(visit["arrived_at"]):
        raise PlanError("The time cannot be before the person arrived.")
    plan = _plan(db, cid, visit["id"])
    if plan and plan["ready_at"]:
        raise PlanError("This person is already marked ready to leave.")
    _begin(db)
    if plan:
        db.execute("UPDATE discharge_plans SET ready_at = ?, ready_by = ? WHERE id = ?", (to_str(when), user["id"], plan["id"]))
    else:
        db.execute("""INSERT INTO discharge_plans(clinic_id, patient_id, visit_id, ready_at, ready_by) VALUES (?,?,?,?,?)""",
                   (cid, visit["patient_id"], visit["id"], to_str(when), user["id"]))
    audit.log(db, cid, user["id"], "discharge.ready", "visit", visit["id"], "")


def plan_for(db, cid, visit_id):
    plan = _plan(db, cid, visit_id)
    if not plan:
        return None
    out = dict(plan)
    out["changes"] = [dict(r) for r in db.execute("SELECT * FROM discharge_plan_changes WHERE clinic_id = ? AND plan_id = ? ORDER BY changed_at, id",
                                                   (cid, plan["id"]))]
    return out


def days_for_visits(db, cid, visit_ids):
    """The expected day for each of these visits that has one."""
    ids = [i for i in visit_ids if _id(i)]
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    return {r["visit_id"]: r["day"] for r in db.execute(f"SELECT visit_id, day FROM discharge_plans WHERE clinic_id = ? AND day IS NOT NULL AND visit_id IN ({marks})",
                                                         [cid] + ids)}


def _when(day, today):
    if not day:
        return "none"
    d = parse_date(day)
    if d < today:
        return "passed"
    if d == today:
        return "today"
    return "tomorrow" if d == today + timedelta(days=1) else "later"


def board(db, clinic, now=None):
    """Inpatients who are here, with their expected day, bed and how long they have been ready to leave."""
    cid, now = clinic["id"], _now(clinic, now)
    rows = db.execute("""SELECT v.id AS visit_id, v.patient_id, v.arrived_at, p.first_name, p.last_name, d.day, d.first_day, d.ready_at,
                         w.name AS ward_name, b.label AS bed_label FROM visits v
                         JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                         LEFT JOIN discharge_plans d ON d.visit_id = v.id AND d.clinic_id = v.clinic_id
                         LEFT JOIN bed_stays s ON s.visit_id = v.id AND s.ended_at IS NULL
                         LEFT JOIN beds b ON b.id = s.bed_id LEFT JOIN wards w ON w.id = b.ward_id
                         WHERE v.clinic_id = ? AND v.visit_type = 'inpatient' AND v.status = 'in'""", (cid,)).fetchall()
    order = list(WHEN)
    out = []
    for r in rows:
        row = dict(r)
        row["when"] = _when(r["day"], now.date())
        row["bed"] = f"{r['ward_name']}, {r['bed_label']}" if r["bed_label"] else None
        row["ready_days"] = (now.date() - parse_dt(r["ready_at"]).date()).days if r["ready_at"] else None
        out.append(row)
    return sorted(out, key=lambda r: (order.index(r["when"]), r["day"] or "", r["arrived_at"], r["visit_id"]))


def report(db, clinic, start, end):
    """For inpatient stays that ended from the first day to the last."""
    cid = clinic["id"]
    first, last = _day(start), _day(end)
    if first > last:
        raise PlanError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise PlanError("Pick a range of one year or less.")
    rows = db.execute("""SELECT v.id, v.ended_at, d.id AS plan_id, d.first_day, d.ready_at FROM visits v
                         LEFT JOIN discharge_plans d ON d.visit_id = v.id AND d.clinic_id = v.clinic_id
                         WHERE v.clinic_id = ? AND v.visit_type = 'inpatient' AND v.status = 'finished' AND substr(v.ended_at, 1, 10) BETWEEN ? AND ?""",
                      (cid, start, end)).fetchall()
    with_day = [r for r in rows if r["first_day"]]
    on_time = sum(1 for r in with_day if r["ended_at"][:10] <= r["first_day"])
    plans = [r["plan_id"] for r in rows if r["plan_id"]]
    changes = {k: 0 for k in REASONS}
    if plans:
        marks = ",".join("?" * len(plans))
        for c in db.execute(f"SELECT reason FROM discharge_plan_changes WHERE clinic_id = ? AND reason != '' AND plan_id IN ({marks})", [cid] + plans):
            changes[c["reason"]] += 1
    ready = [r for r in rows if r["ready_at"]]
    return {"left": len(rows), "with_day": len(with_day), "by_first_day": on_time,
            "by_first_day_pct": round(100 * on_time / len(with_day)) if with_day else None, "changes": changes, "ready": len(ready),
            "days_after_ready": sum(max(0, (parse_dt(r["ended_at"]).date() - parse_dt(r["ready_at"]).date()).days) for r in ready)}
