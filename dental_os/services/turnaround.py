"""Turnaround times for lab tests and imaging exams (version 0.207).

How long a result takes is one of the first things a hospital is asked about. The lab (0.84) and imaging (0.85) orders already keep the time
of each step; this report measures the time between them, for the orders placed in a range of up to a year. It stores nothing.

For lab tests the steps are: ordered, specimen taken, result entered, result checked. For imaging exams: ordered, exam done, report
written, report checked. For each kind of test or exam, and for all of them, split by priority (routine or urgent), the report gives the
orders placed (by the name of the test or exam as it was when ordered), how many were cancelled, how many reached a checked result, and for each step the median minutes and the 90th centile (the
time nine in ten were done within, by the nearest-rank method), counting only the orders that reached that step. The whole time from order
to checked result is given the same way.

The steps' times are kept by the database in UTC, so the dates of the range are in UTC too, and the page says so."""
import math
from statistics import median

from .timeutil import parse_date, parse_dt

MAX_DAYS = 366
LAB_STEPS = (("ordered_at", "collected_at"), ("collected_at", "result_at"), ("result_at", "verified_at"), ("ordered_at", "verified_at"))
IMAGING_STEPS = (("ordered_at", "performed_at"), ("performed_at", "reported_at"), ("reported_at", "verified_at"), ("ordered_at", "verified_at"))


class TurnaroundError(Exception):
    pass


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


def _summarise(rows, steps):
    out = {"orders": len(rows), "cancelled": sum(1 for r in rows if r["status"] == "cancelled"),
           "checked": sum(1 for r in rows if r["status"] == "verified"), "steps": []}
    for a, b in steps:
        waits = [max(0, int((_at(r[b]) - _at(r[a])).total_seconds() // 60)) for r in rows
                 if r["status"] != "cancelled" and r[a] and r[b]]
        out["steps"].append({"done": len(waits), "median": median(waits) if waits else None, "p90": centile_90(waits)})
    return out


def _group(rows, steps, name_key):
    names = sorted({r[name_key] for r in rows}, key=str.lower)
    groups = []
    for name in names:
        mine = [r for r in rows if r[name_key] == name]
        groups.append({"name": name, "all": _summarise(mine, steps),
                       "routine": _summarise([r for r in mine if r["priority"] == "routine"], steps),
                       "urgent": _summarise([r for r in mine if r["priority"] == "urgent"], steps)})
    return {"rows": groups, "all": _summarise(rows, steps), "routine": _summarise([r for r in rows if r["priority"] == "routine"], steps),
            "urgent": _summarise([r for r in rows if r["priority"] == "urgent"], steps)}


def report(db, clinic, start, end):
    cid = clinic["id"]
    first, last = _range(start, end)
    lab = [dict(r) for r in db.execute("""SELECT status, priority, ordered_at, collected_at, result_at, verified_at, test_name AS name
                                          FROM lab_orders WHERE clinic_id = ? AND substr(ordered_at, 1, 10) BETWEEN ? AND ?""",
                                       (cid, first.isoformat(), last.isoformat())).fetchall()]
    imaging = [dict(r) for r in db.execute("""SELECT status, priority, ordered_at, performed_at, reported_at, verified_at, exam_name AS name
                                              FROM imaging_orders WHERE clinic_id = ? AND substr(ordered_at, 1, 10) BETWEEN ? AND ?""",
                                           (cid, first.isoformat(), last.isoformat())).fetchall()]
    return {"start": start, "end": end, "lab": _group(lab, LAB_STEPS, "name"), "imaging": _group(imaging, IMAGING_STEPS, "name")}
