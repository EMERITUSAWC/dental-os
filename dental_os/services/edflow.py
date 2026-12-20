"""Emergency department flow: the senior review, the bed request after a decision to admit, and the wait from the decision to admission
(version 0.171).

The emergency pages (0.86) record arrival, the first clinician contact and the decision. NHS England's A&E statistics also count the wait from the
decision to admit to admission (the 12-hour measure: from the decision, to the time the person leaves the department for a ward, a theatre or
another place on the way to a bed), and departments track when a senior clinician reviewed the person and when a bed was asked for.

The senior review and the bed request are recorded on the emergency pages (0.130, in ed_milestones); this step first had its own way of
recording them, folded into 0.130's at the merge into main. Admission is the end of the emergency
visit as admitted. The admissions page shows the people with a decision to admit still in the department: minutes since the decision, whether a
bed was asked for, and a mark past 12 hours. The report gives, for decisions to admit in a range of days, how many, the median minutes to the bed
request and to admission, how many waited over 12 hours, and for arrivals in the range the share with a senior review and the median minutes
from arrival to it."""
from statistics import median

from .timeutil import now_local, parse_date, parse_dt, to_str

TWELVE_HOURS = 12 * 60


class FlowError(Exception):
    pass


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _minutes(start, end):
    return int((parse_dt(end) - parse_dt(start)).total_seconds() // 60)


def _milestones(db, cid, vid):
    """The senior review and bed request times that 0.130 records, by kind."""
    row = db.execute("SELECT senior_review_at, bed_requested_at FROM ed_milestones WHERE clinic_id = ? AND visit_id = ?", (cid, vid)).fetchone()
    out = {}
    if row and row["senior_review_at"]:
        out["senior_review"] = row["senior_review_at"]
    if row and row["bed_requested_at"]:
        out["bed_request"] = row["bed_requested_at"]
    return out


def waiting(db, clinic, now=None):
    """People with a decision to admit who are still in the department, longest wait first."""
    cid, now = clinic["id"], _now(clinic, now)
    out = []
    for r in db.execute("""SELECT v.id, v.patient_id, v.arrived_at, p.first_name, p.last_name, e.decision_at FROM visits v
                           JOIN ed_episodes e ON e.visit_id = v.id AND e.clinic_id = v.clinic_id
                           JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                           WHERE v.clinic_id = ? AND v.visit_type = 'emergency' AND v.status = 'in' AND e.decision = 'admit'
                           ORDER BY e.decision_at, v.id""", (cid,)).fetchall():
        marks = _milestones(db, cid, r["id"])
        minutes = max(0, _minutes(r["decision_at"], to_str(now)))
        out.append(dict(r, minutes=minutes, over_12=minutes > TWELVE_HOURS, bed_request=marks.get("bed_request"), senior_review=marks.get("senior_review")))
    return out


def for_visit(db, cid, vid):
    return _milestones(db, cid, vid)


def report(db, clinic, start, end):
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise FlowError("Give both dates as 2026-12-31.")
    if last < first:
        raise FlowError("The end date must not be before the start date.")
    if (last - first).days > 366:
        raise FlowError("Pick a range of one year or less.")
    cid, span = clinic["id"], (first.isoformat(), last.isoformat())
    admits = db.execute("""SELECT v.id, v.status, v.ended_at, v.disposition, e.decision_at FROM visits v
                           JOIN ed_episodes e ON e.visit_id = v.id AND e.clinic_id = v.clinic_id
                           WHERE v.clinic_id = ? AND v.visit_type = 'emergency' AND e.decision = 'admit'
                             AND substr(e.decision_at, 1, 10) BETWEEN ? AND ?""", (cid, *span)).fetchall()
    to_bed, to_admission, over = [], [], 0
    for a in admits:
        marks = _milestones(db, cid, a["id"])
        if marks.get("bed_request"):
            to_bed.append(_minutes(a["decision_at"], marks["bed_request"]))
        if a["status"] == "finished" and a["disposition"] == "admitted" and a["ended_at"]:
            wait = _minutes(a["decision_at"], a["ended_at"])
            to_admission.append(wait)
            over += wait > TWELVE_HOURS
    arrivals = db.execute("""SELECT v.id, v.arrived_at FROM visits v WHERE v.clinic_id = ? AND v.visit_type = 'emergency'
                             AND substr(v.arrived_at, 1, 10) BETWEEN ? AND ?""", (cid, *span)).fetchall()
    reviews = []
    for v in arrivals:
        at = _milestones(db, cid, v["id"]).get("senior_review")
        if at:
            reviews.append(_minutes(v["arrived_at"], at))
    return {"admits": len(admits), "bed_requested": len(to_bed), "median_to_bed": median(to_bed) if to_bed else None,
            "admitted": len(to_admission), "median_to_admission": median(to_admission) if to_admission else None, "over_12": over,
            "arrivals": len(arrivals), "senior_reviewed": round(100 * len(reviews) / len(arrivals)) if arrivals else None,
            "median_to_review": median(reviews) if reviews else None}
