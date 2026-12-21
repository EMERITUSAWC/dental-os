"""Bed occupancy and length of stay (version 0.204).

A hospital manager needs to know how full the wards are and how long people stay. This report counts them for a range of days, from the
beds and bed stays already kept (0.81) and the inpatient visits. It stores nothing.

Beds are counted the way NHS England counts overnight beds for its KH03 return: a bed is occupied on a day when somebody is in it at midnight at
the end of that day. So a day is counted only once its midnight has passed; today is never counted. A bed is available on a day when it and its
ward are in use now and it was set up on or before that day, and a bed that somebody was in at midnight always counts as available too, so a
ward is never more than full. Since 0.206 a bed taken out of use keeps when and why, so it counts as out of use only at the midnights it was
out, and since 0.207 a ward the same; a bed or ward taken out before then, with no date kept, counts as out on every past day. Day units are left out of the
midnight count (KH03 counts day-only beds in another way) and listed by name.

Occupancy is the occupied bed days as a share of the available bed days. Length of stay is counted for the inpatient stays that ended in the
range, in whole days from the day of arrival to the day of leaving (a stay that ends on the day it began is 0 days), as the average and the
median. The report also counts the inpatient stays that began in the range and the people who died."""
from datetime import timedelta
from statistics import median

from .timeutil import now_local, parse_date

MAX_DAYS = 366


class StatsError(Exception):
    pass


def _range(start, end):
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise StatsError("Give both dates as 2026-12-31.")
    if first.isoformat() != start or last.isoformat() != end:
        raise StatsError("Give both dates as 2026-12-31.")
    if first > last:
        raise StatsError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise StatsError("Pick a range of one year or less.")
    return first, last


def report(db, clinic, start, end, now=None):
    cid = clinic["id"]
    first, last = _range(start, end)
    today = (now or now_local(clinic["timezone"])).date()
    counted_to = min(last, today - timedelta(days=1))
    days = max(0, (counted_to - first).days + 1)
    wards = [dict(r) for r in db.execute("SELECT id, name, kind, active FROM wards WHERE clinic_id = ?", (cid,)).fetchall()]
    wards.sort(key=lambda w: (w["name"].lower(), w["id"]))
    overnight = [w for w in wards if w["kind"] != "day_unit"]
    by_ward = {w["id"]: w for w in overnight}
    beds = [dict(r) for r in db.execute("SELECT id, ward_id, active, substr(created_at, 1, 10) AS made FROM beds WHERE clinic_id = ?",
                                        (cid,)).fetchall()]
    ward_of = {b["id"]: b["ward_id"] for b in beds}
    shut = {}                                                     # 0.206: the dated times each bed was out of use
    for c in db.execute("SELECT bed_id, closed_at, reopened_at FROM bed_closures WHERE clinic_id = ?", (cid,)).fetchall():
        shut.setdefault(c["bed_id"], []).append((c["closed_at"], c["reopened_at"]))
    for b in beds:                                                # out of use with no dated time out (before 0.206): out on every day
        b["undated"] = not b["active"] and not any(end is None for _, end in shut.get(b["id"], []))
    ward_shut = {}                                                # 0.207: the same for wards
    for c in db.execute("SELECT ward_id, closed_at, reopened_at FROM ward_closures WHERE clinic_id = ?", (cid,)).fetchall():
        ward_shut.setdefault(c["ward_id"], []).append((c["closed_at"], c["reopened_at"]))
    for w in overnight:
        w["undated"] = not w["active"] and not any(end is None for _, end in ward_shut.get(w["id"], []))
    for w in overnight:
        w.update(available=0, occupied=0, started=0)
    stays = []
    if days:
        first_mid = (first + timedelta(days=1)).isoformat() + " 00:00"
        last_mid = (counted_to + timedelta(days=1)).isoformat() + " 00:00"
        stays = db.execute("""SELECT bed_id, started_at, ended_at FROM bed_stays WHERE clinic_id = ? AND started_at <= ?
                              AND (ended_at IS NULL OR ended_at > ?)""", (cid, last_mid, first_mid)).fetchall()
    for n in range(days):
        day = first + timedelta(days=n)
        midnight = (day + timedelta(days=1)).isoformat() + " 00:00"
        occupied = {s["bed_id"] for s in stays if s["started_at"] <= midnight and (s["ended_at"] is None or s["ended_at"] > midnight)}
        open_wards = {w["id"] for w in overnight if not w["undated"]
                      and not any(start <= midnight and (end is None or end > midnight) for start, end in ward_shut.get(w["id"], []))}
        available = {b["id"] for b in beds if not b["undated"] and b["made"] <= day.isoformat() and b["ward_id"] in open_wards
                     and not any(start <= midnight and (end is None or end > midnight) for start, end in shut.get(b["id"], []))} | occupied
        for bid in available:
            if ward_of.get(bid) in by_ward:
                by_ward[ward_of[bid]]["available"] += 1
        for bid in occupied:
            if ward_of.get(bid) in by_ward:
                by_ward[ward_of[bid]]["occupied"] += 1
    for r in db.execute("""SELECT bed_id FROM bed_stays WHERE clinic_id = ? AND substr(started_at, 1, 10) BETWEEN ? AND ?""",
                        (cid, first.isoformat(), last.isoformat())).fetchall():
        if ward_of.get(r["bed_id"]) in by_ward:
            by_ward[ward_of[r["bed_id"]]]["started"] += 1
    rows = []
    for w in overnight:
        if not (w["available"] or w["started"]):
            continue
        rows.append(dict(w, share=round(w["occupied"] * 100 / w["available"], 1) if w["available"] else None,
                         avg_available=round(w["available"] / days, 1) if days else None,
                         avg_occupied=round(w["occupied"] / days, 1) if days else None))
    total = {k: sum(r[k] for r in rows) for k in ("available", "occupied", "started")}
    total["share"] = round(total["occupied"] * 100 / total["available"], 1) if total["available"] else None
    left = db.execute("""SELECT arrived_at, ended_at, disposition FROM visits WHERE clinic_id = ? AND visit_type = 'inpatient'
                         AND status = 'finished' AND substr(ended_at, 1, 10) BETWEEN ? AND ?""",
                      (cid, first.isoformat(), last.isoformat())).fetchall()
    lengths = [(parse_date(v["ended_at"][:10]) - parse_date(v["arrived_at"][:10])).days for v in left]
    began = db.execute("""SELECT COUNT(*) FROM visits WHERE clinic_id = ? AND visit_type = 'inpatient' AND status IN ('in','finished')
                          AND substr(arrived_at, 1, 10) BETWEEN ? AND ?""", (cid, first.isoformat(), last.isoformat())).fetchone()[0]
    return {"start": start, "end": end, "days": days, "counted_to": counted_to.isoformat() if days else None, "wards": rows, "total": total,
            "day_units": [w["name"] for w in wards if w["kind"] == "day_unit"], "admissions": began, "discharges": len(left),
            "deaths": sum(1 for v in left if v["disposition"] == "died"),
            "los_mean": round(sum(lengths) / len(lengths), 1) if lengths else None,
            "los_median": median(lengths) if lengths else None}
