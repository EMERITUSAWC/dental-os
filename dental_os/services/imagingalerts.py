"""Alerts for critical, urgent and significant unexpected imaging findings (version 0.164).

A report that needs someone to act on it may not be read in time if it only sits in the record. The Royal College of Radiologists (RCR, 2016)
asks reporters to flag such reports with a fail-safe alert, and asks for a permanent record of who has read the report and who has taken
responsibility for acting on it. It names two kinds: critical and urgent findings, where emergency action is needed as soon as possible or a
medical review within 24 hours, and significant unexpected findings, which the reporter judges important, with no set time.

Here a clinician raises one alert on a written report (before or after it is checked). The alert stays open, on the imaging alerts page, until a
different clinician records that they have taken responsibility, who told them and how, and what happens next. A critical or urgent alert open
for more than 24 hours is shown as overdue. The report counts alerts raised in a period, how many were acknowledged, the median hours to
acknowledgement, and the share of critical alerts acknowledged within 24 hours.

The words typed (who told them, the next step) stay with the alert, never in the activity log, and anonymising a person clears them."""
from statistics import median

from . import audit, permissions
from .imagingorders import ImagingOrderError as ImagingAlertError
from .timeutil import now_local, parse_date, parse_dt, to_str

LEVELS = {"critical": "Critical or urgent", "unexpected": "Significant unexpected finding"}
CRITICAL_HOURS = 24
MAX_TOLD, MAX_ACTION = 200, 200


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _clinical(user):
    if not permissions.can_clinical(user):
        raise ImagingAlertError("Only clinical staff can handle imaging alerts.")


def _words(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


def raise_alert(db, clinic, user, order_id, level, now=None):
    """Flag a written report for action. One alert per exam."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    row = db.execute("SELECT * FROM imaging_orders WHERE id = ? AND clinic_id = ?", (order_id, cid)).fetchone() if _id(order_id) else None
    if not row:
        raise ImagingAlertError("That exam was not found.")
    if row["status"] not in ("reported", "verified"):
        raise ImagingAlertError("Write the report before raising an alert.")
    if not isinstance(level, str) or level not in LEVELS:
        raise ImagingAlertError("Pick critical or urgent, or significant unexpected finding.")
    if db.execute("SELECT 1 FROM imaging_alerts WHERE order_id = ? AND clinic_id = ?", (row["id"], cid)).fetchone():
        raise ImagingAlertError("This report already has an alert.")
    aid = db.execute("INSERT INTO imaging_alerts(clinic_id, order_id, patient_id, level, raised_by, raised_at) VALUES (?,?,?,?,?,?)",
                     (cid, row["id"], row["patient_id"], level, user["id"], to_str(now))).lastrowid
    audit.log(db, cid, user["id"], "radiology.alert", "patient", row["patient_id"], level)
    return aid


def acknowledge(db, clinic, user, alert_id, told, action, now=None):
    """A clinician other than the one who raised the alert takes responsibility for acting on it."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    row = db.execute("SELECT * FROM imaging_alerts WHERE id = ? AND clinic_id = ?", (alert_id, cid)).fetchone() if _id(alert_id) else None
    if not row:
        raise ImagingAlertError("That alert was not found.")
    if row["acknowledged_at"]:
        raise ImagingAlertError("Someone has already taken responsibility for this alert.")
    if row["raised_by"] == user["id"]:
        raise ImagingAlertError("The person who raised the alert cannot acknowledge it.")
    told, action = _words(told), _words(action)
    if len(told) < 3:
        raise ImagingAlertError("Say who told you about the finding, and how.")
    if len(told) > MAX_TOLD:
        raise ImagingAlertError("Keep who told you to 200 characters.")
    if len(action) < 3:
        raise ImagingAlertError("Say what happens next.")
    if len(action) > MAX_ACTION:
        raise ImagingAlertError("Keep the next step to 200 characters.")
    if to_str(now) < row["raised_at"]:
        raise ImagingAlertError("The alert cannot be acknowledged before it was raised.")
    db.execute("UPDATE imaging_alerts SET told = ?, action = ?, acknowledged_by = ?, acknowledged_at = ? WHERE id = ? AND clinic_id = ?",
               (told, action, user["id"], to_str(now), row["id"], cid))
    audit.log(db, cid, user["id"], "radiology.alert_ack", "patient", row["patient_id"])


def _hours(a, b):
    return (parse_dt(b) - parse_dt(a)).total_seconds() / 3600


def alerts(db, clinic, open_only=True, patient_id=None, now=None):
    """Alerts with the exam, the person and how long they have been (or were) open; critical ones first, then the oldest."""
    cid, now = clinic["id"], _now(clinic, now)
    sql = """SELECT a.*, o.exam_name, o.impression, p.first_name, p.last_name, u.display_name AS raised_name, k.display_name AS ack_name
             FROM imaging_alerts a JOIN imaging_orders o ON o.id = a.order_id AND o.clinic_id = a.clinic_id
             JOIN patients p ON p.id = a.patient_id AND p.clinic_id = a.clinic_id
             LEFT JOIN users u ON u.id = a.raised_by LEFT JOIN users k ON k.id = a.acknowledged_by WHERE a.clinic_id = ?"""
    args = [cid]
    if open_only:
        sql += " AND a.acknowledged_at IS NULL"
    if patient_id is not None:
        sql += " AND a.patient_id = ?"
        args.append(patient_id)
    out = []
    for r in db.execute(sql + " ORDER BY CASE a.level WHEN 'critical' THEN 0 ELSE 1 END, a.raised_at, a.id", args).fetchall():
        d = dict(r)
        hours = _hours(r["raised_at"], r["acknowledged_at"] or to_str(now))
        d["hours"] = int(hours)
        d["overdue"] = r["level"] == "critical" and not r["acknowledged_at"] and hours > CRITICAL_HOURS
        out.append(d)
    return out


def for_orders(db, cid, order_ids):
    """The alert on each of these exams, by exam id."""
    if not order_ids:
        return {}
    marks = ",".join("?" * len(order_ids))
    return {r["order_id"]: r for r in db.execute(f"SELECT * FROM imaging_alerts WHERE clinic_id = ? AND order_id IN ({marks})", [cid, *order_ids])}


def report(db, clinic, start, end, now=None):
    """Alerts raised between two dates (at most a year apart) by level, how many were acknowledged, the median hours to acknowledgement, the
    share of critical alerts acknowledged within 24 hours, and how many critical alerts are still open past 24 hours."""
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise ImagingAlertError("Give both dates as 2026-12-31.")
    if last < first:
        raise ImagingAlertError("The end date must not be before the start date.")
    if (last - first).days > 366:
        raise ImagingAlertError("Pick a range of one year or less.")
    cid, now = clinic["id"], _now(clinic, now)
    rows = db.execute("SELECT * FROM imaging_alerts WHERE clinic_id = ? AND substr(raised_at, 1, 10) BETWEEN ? AND ?",
                      (cid, first.isoformat(), last.isoformat())).fetchall()
    done = [r for r in rows if r["acknowledged_at"]]
    waits = [_hours(r["raised_at"], r["acknowledged_at"]) for r in done]
    crit = [r for r in rows if r["level"] == "critical"]
    in_time = [r for r in crit if r["acknowledged_at"] and _hours(r["raised_at"], r["acknowledged_at"]) <= CRITICAL_HOURS]
    late_open = [r for r in crit if not r["acknowledged_at"] and _hours(r["raised_at"], to_str(now)) > CRITICAL_HOURS]
    return {"raised": len(rows), "by_level": {k: sum(1 for r in rows if r["level"] == k) for k in LEVELS}, "acknowledged": len(done),
            "median_hours": round(median(waits), 1) if waits else None,
            "critical_in_time": round(100 * len(in_time) / len(crit)) if crit else None, "critical_overdue": len(late_open)}
