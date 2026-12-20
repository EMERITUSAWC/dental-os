"""Critical lab results passed on in time (version 0.201).

A critical lab result (a value past the test's critical limits) raises an alert that stays open until a clinician records who was told
(0.93). Each hospital says how quickly a critical result must reach someone who can act on it. A manager sets that time here, in minutes,
from 1 to 1440. No number is built in: the time is set by each hospital's own policy. Without a setting, nothing is marked overdue.

The open alerts list shows how long each alert has been open and marks the ones past the set time. The report gives, for a range of up to a
year: the alerts raised, how many were passed on, how many within the set time (and the share), the median minutes to pass one on, and how
many are still open. Alert times are kept by the database in UTC, so the open minutes and the report's dates are in UTC too.

Nothing is stored but the setting. The audit trail says the setting changed, with the minutes, never anything typed."""
from datetime import datetime, timezone
from statistics import median

from . import audit, labpanels as LP
from .billing import _begin
from .timeutil import parse_date, parse_dt

MAX_MINUTES, MAX_DAYS = 1440, 366


class CriticalError(Exception):
    pass


def _utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None, second=0, microsecond=0)


def _at(text):
    """A time kept by the database ('YYYY-MM-DD HH:MM:SS', UTC), to the minute."""
    return parse_dt(str(text)[:16])


def set_minutes(db, clinic, user, minutes, now=None):
    """How many minutes a critical result may stay open; blank takes the setting off."""
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise CriticalError("Only a manager can set the time for passing on critical results.")
    text = minutes.strip() if isinstance(minutes, str) else None
    if text == "":
        _begin(db)
        db.execute("DELETE FROM lab_critical_settings WHERE clinic_id = ?", (cid,))
    else:
        if text is None or not (text.isascii() and text.isdigit()) or not 1 <= int(text) <= MAX_MINUTES:
            raise CriticalError("Give the minutes as a whole number from 1 to 1440, or leave it blank.")
        _begin(db)
        db.execute("""INSERT INTO lab_critical_settings(clinic_id, minutes) VALUES (?,?)
                      ON CONFLICT(clinic_id) DO UPDATE SET minutes = excluded.minutes""", (cid, int(text)))
    audit.log(db, cid, user["id"], "lab.critical_minutes", "clinic", cid, text or "none")


def minutes(db, cid):
    row = db.execute("SELECT minutes FROM lab_critical_settings WHERE clinic_id = ?", (cid,)).fetchone()
    return row["minutes"] if row else None


def open_list(db, clinic, now=None):
    """The open critical alerts, oldest first, with the minutes open and a mark when past the set time."""
    now = now or _utc_now()
    limit = minutes(db, clinic["id"])
    out = []
    for a in LP.alerts(db, clinic["id"]):
        open_for = max(0, int((now - _at(a["raised_at"])).total_seconds() // 60))
        out.append(dict(a, minutes_open=open_for, overdue=limit is not None and open_for > limit))
    return out


def report(db, clinic, start, end, now=None):
    """Critical alerts raised from the first day to the last (UTC dates): raised, passed on, passed on in time, the median minutes, and
    how many are still open."""
    cid = clinic["id"]
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise CriticalError("Give both dates as 2026-12-31.")
    if first.isoformat() != start or last.isoformat() != end:
        raise CriticalError("Give both dates as 2026-12-31.")
    if first > last:
        raise CriticalError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise CriticalError("Pick a range of one year or less.")
    limit = minutes(db, cid)
    rows = db.execute("""SELECT raised_at, acknowledged_at FROM lab_alerts WHERE clinic_id = ? AND substr(raised_at, 1, 10) BETWEEN ? AND ?""",
                      (cid, start, end)).fetchall()
    waits = [int((_at(r["acknowledged_at"]) - _at(r["raised_at"])).total_seconds() // 60) for r in rows if r["acknowledged_at"]]
    in_time = sum(1 for w in waits if w <= limit) if limit is not None else None
    return {"start": start, "end": end, "minutes": limit, "raised": len(rows), "passed_on": len(waits), "open": len(rows) - len(waits),
            "in_time": in_time, "in_time_share": round(in_time * 100 / len(rows), 1) if limit is not None and rows else None,
            "median_minutes": median(waits) if waits else None}
