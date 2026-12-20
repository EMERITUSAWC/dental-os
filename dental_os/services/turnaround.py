"""Turnaround times for lab tests and imaging exams (version 0.207).

How long a result takes is one of the first things a hospital is asked about. The lab (0.84) and imaging (0.85) orders already keep the time
of each step; this report measures the time between them, for the orders placed in a range of up to a year. It stores nothing.

For lab tests the steps are: ordered, specimen taken, result entered, result checked. For imaging exams: ordered, exam done, report
written, report checked. For each kind of test or exam, and for all of them, split by priority (routine or urgent), the report gives the
orders placed (by the name of the test or exam as it was when ordered), how many were cancelled, how many reached a checked result, and for each step the median minutes and the 90th centile (the
time nine in ten were done within, by the nearest-rank method), counting only the orders that reached that step. The whole time from order
to checked result is given the same way.

The steps' times are kept by the database in UTC, so the dates of the range are in UTC too, and the page says so.

Since 0.208 a manager can set a target for the whole time from order to checked result, for lab tests and for imaging exams, routine and
urgent apart, from 1 minute to 7 days. No number is built in: each hospital sets its own. The report then gives, for the orders with a checked
result whose priority has a target, how many were within it, and the page lists the open orders already past their target, longest over
first. The audit trail says `turnaround.target` with the kind, the priority and the minutes."""
import math
from datetime import datetime, timezone
from statistics import median

from . import audit
from .billing import _begin
from .timeutil import parse_date, parse_dt

MAX_DAYS = 366
LAB_STEPS = (("ordered_at", "collected_at"), ("collected_at", "result_at"), ("result_at", "verified_at"), ("ordered_at", "verified_at"))
IMAGING_STEPS = (("ordered_at", "performed_at"), ("performed_at", "reported_at"), ("reported_at", "verified_at"), ("ordered_at", "verified_at"))


KINDS = {"lab": "Lab tests", "imaging": "Imaging exams"}
PRIORITIES = ("routine", "urgent")
MAX_TARGET = 7 * 24 * 60
OPEN = {"lab": ("ordered", "collected", "resulted"), "imaging": ("ordered", "performed", "reported")}


class TurnaroundError(Exception):
    pass


def _utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def set_target(db, clinic, user, kind, priority, minutes):
    """The target in minutes from order to checked result for one kind and priority; blank takes it off."""
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise TurnaroundError("Only a manager can set turnaround targets.")
    if kind not in KINDS or priority not in PRIORITIES:
        raise TurnaroundError("Pick the kind and the priority from the list.")
    text = minutes.strip() if isinstance(minutes, str) else None
    if text == "":
        _begin(db)
        db.execute("DELETE FROM turnaround_targets WHERE clinic_id = ? AND kind = ? AND priority = ?", (cid, kind, priority))
    else:
        if text is None or not (text.isascii() and text.isdigit()) or not 1 <= int(text) <= MAX_TARGET:
            raise TurnaroundError("Give the target as whole minutes from 1 to 10080, or leave it blank.")
        _begin(db)
        db.execute("""INSERT INTO turnaround_targets(clinic_id, kind, priority, minutes) VALUES (?,?,?,?)
                      ON CONFLICT(clinic_id, kind, priority) DO UPDATE SET minutes = excluded.minutes""", (cid, kind, priority, int(text)))
    audit.log(db, cid, user["id"], "turnaround.target", "clinic", cid, f"{kind} {priority} {text or 'none'}")


def targets(db, cid):
    """{(kind, priority): minutes} for the targets set."""
    return {(r["kind"], r["priority"]): r["minutes"] for r in
            db.execute("SELECT kind, priority, minutes FROM turnaround_targets WHERE clinic_id = ?", (cid,)).fetchall()}


def _at(text):
    return parse_dt(str(text)[:16])


def _range(start, end):
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise TurnaroundError("Give both dates as 2026-12-31.")
    if first.isoformat() != start or last.isoformat() != end:
        raise TurnaroundError("Give both dates as 2026-12-31.")
    if first > last:
        raise TurnaroundError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise TurnaroundError("Pick a range of one year or less.")
    return first, last


def centile_90(values):
    """The 90th centile by the nearest-rank method: the smallest value with at least nine in ten of the values at or below it."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.9 * len(ordered)) - 1)]


def _summarise(rows, steps, goal=None):
    out = {"orders": len(rows), "cancelled": sum(1 for r in rows if r["status"] == "cancelled"),
           "checked": sum(1 for r in rows if r["status"] == "verified"), "steps": []}
    goal = goal or {}
    timed = [r for r in rows if r["status"] == "verified" and r["priority"] in goal]
    met = sum(1 for r in timed if (_at(r["verified_at"]) - _at(r["ordered_at"])).total_seconds() // 60 <= goal[r["priority"]])
    out["with_target"], out["in_target"] = len(timed), met
    out["in_target_share"] = round(met * 100 / len(timed), 1) if timed else None
    for a, b in steps:
        waits = [max(0, int((_at(r[b]) - _at(r[a])).total_seconds() // 60)) for r in rows
                 if r["status"] != "cancelled" and r[a] and r[b]]
        out["steps"].append({"done": len(waits), "median": median(waits) if waits else None, "p90": centile_90(waits)})
    return out


def _group(rows, steps, name_key, goal):
    names = sorted({r[name_key] for r in rows}, key=str.lower)
    groups = []
    for name in names:
        mine = [r for r in rows if r[name_key] == name]
        groups.append({"name": name, "all": _summarise(mine, steps, goal),
                       "routine": _summarise([r for r in mine if r["priority"] == "routine"], steps, goal),
                       "urgent": _summarise([r for r in mine if r["priority"] == "urgent"], steps, goal)})
    return {"rows": groups, "all": _summarise(rows, steps, goal),
            "routine": _summarise([r for r in rows if r["priority"] == "routine"], steps, goal),
            "urgent": _summarise([r for r in rows if r["priority"] == "urgent"], steps, goal)}


def report(db, clinic, start, end):
    cid = clinic["id"]
    first, last = _range(start, end)
    lab = [dict(r) for r in db.execute("""SELECT status, priority, ordered_at, collected_at, result_at, verified_at, test_name AS name
                                          FROM lab_orders WHERE clinic_id = ? AND substr(ordered_at, 1, 10) BETWEEN ? AND ?""",
                                       (cid, first.isoformat(), last.isoformat())).fetchall()]
    imaging = [dict(r) for r in db.execute("""SELECT status, priority, ordered_at, performed_at, reported_at, verified_at, exam_name AS name
                                              FROM imaging_orders WHERE clinic_id = ? AND substr(ordered_at, 1, 10) BETWEEN ? AND ?""",
                                           (cid, first.isoformat(), last.isoformat())).fetchall()]
    goals = targets(db, cid)
    lab_goal = {p: m for (k, p), m in goals.items() if k == "lab"}
    img_goal = {p: m for (k, p), m in goals.items() if k == "imaging"}
    return {"start": start, "end": end, "lab": _group(lab, LAB_STEPS, "name", lab_goal), "imaging": _group(imaging, IMAGING_STEPS, "name", img_goal)}


def overdue(db, clinic, now=None):
    """Open orders already past their target, longest over first."""
    cid = clinic["id"]
    now = now or _utc_now()
    goals = targets(db, cid)
    out = []
    for kind, table, name in (("lab", "lab_orders", "test_name"), ("imaging", "imaging_orders", "exam_name")):
        states = OPEN[kind]
        rows = db.execute(f"""SELECT o.id, o.patient_id, o.priority, o.status, o.ordered_at, o.{name} AS name, p.first_name, p.last_name
                              FROM {table} o JOIN patients p ON p.id = o.patient_id
                              WHERE o.clinic_id = ? AND o.status IN (?,?,?)""", (cid, *states)).fetchall()
        for r in rows:
            goal = goals.get((kind, r["priority"]))
            if goal is None:
                continue
            open_for = max(0, int((now - _at(r["ordered_at"])).total_seconds() // 60))
            if open_for > goal:
                out.append(dict(r, kind=kind, minutes_open=open_for, target=goal, over=open_for - goal))
    return sorted(out, key=lambda r: (-r["over"], r["kind"], r["id"]))

