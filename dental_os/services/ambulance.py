"""Ambulance pre-alerts and handovers (version 0.160).

An ambulance crew can ring ahead (a pre-alert) with the call sign, when they expect to arrive and a short summary. Once the ambulance is outside the
emergency department its arrival is recorded, and the clock runs until a clinician accepts the handover of the person from the crew. NHS England
(letter of 15 November 2017) asks hospitals to accept every handover within 15 minutes of the ambulance arriving, to escalate when a handover goes
past 30 minutes and to treat one past 60 minutes as a serious incident. The board shows ambulances expected and ambulances waiting, with how long
each has waited against those limits. The report gives, for a range of days, how many arrived, the median minutes to handover, the share handed
over within 15 minutes and how many went past 30 and 60.

An arrival is handed over to an emergency visit that is going on, for a person registered as arriving by ambulance, and each such visit takes one
ambulance. A pre-alert that does not come (diverted elsewhere, not brought in) is cancelled with a reason from a fixed list.
The pre-alert summary and the crew member's name stay with the record, never in the activity log, and anonymising a person clears them."""
from statistics import median

from . import audit, permissions, visits as V
from .emergency import EmergencyError as AmbulanceError, get as episode
from .timeutil import now_local, parse_date, parse_dt, to_str

ACCEPT_MINUTES, ESCALATE_MINUTES, SERIOUS_MINUTES = 15, 30, 60
CANCEL_REASONS = {"diverted": "Taken to another hospital", "not_conveyed": "Not brought in", "duplicate": "Entered twice", "other": "Other"}
STATES = {"expected": "Expected", "arrived": "Waiting to hand over", "handed_over": "Handed over", "cancelled": "Cancelled"}
MAX_SERVICE, MAX_CALL_SIGN, MAX_SUMMARY, MAX_CREW = 80, 20, 500, 80
TIME_HELP = "Give the time as 2026-12-31 14:30."


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _clinical(user):
    if not permissions.can_clinical(user):
        raise AmbulanceError("Only clinical staff can record ambulances.")


def _words(value, most, too_long):
    value = " ".join(value.split()) if isinstance(value, str) else ""
    if len(value) > most:
        raise AmbulanceError(too_long)
    return value


def _time(at, now, floor=None, too_early="The time cannot be before the step before it.", future_ok=False):
    if at in (None, ""):
        when = now
    else:
        try:
            when = parse_dt(str(at).strip().replace("T", " ")[:16])
        except ValueError:
            raise AmbulanceError(TIME_HELP)
    if not future_ok and when > now:
        raise AmbulanceError("The time cannot be in the future.")
    if floor and when < parse_dt(floor):
        raise AmbulanceError(too_early)
    return when


def _crew(service, call_sign):
    service = _words(service, MAX_SERVICE, "Keep the ambulance service to 80 characters.")
    if len(service) < 2:
        raise AmbulanceError("Name the ambulance service.")
    call_sign = _words(call_sign, MAX_CALL_SIGN, "Keep the call sign to 20 characters.")
    return service, call_sign


def _get(db, cid, arrival_id):
    row = db.execute("SELECT * FROM ambulance_arrivals WHERE id = ? AND clinic_id = ?", (arrival_id, cid)).fetchone() if _id(arrival_id) else None
    if not row:
        raise AmbulanceError("That ambulance was not found.")
    return row


def prealert(db, clinic, user, service, call_sign, expected_at, summary, now=None):
    """A crew rings ahead. The summary is what they said (for example age, time, mechanism, injuries, signs and treatment)."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    service, call_sign = _crew(service, call_sign)
    expected = _time(expected_at, now, to_str(now), "The expected time cannot be in the past.", future_ok=True)
    summary = _words(summary, MAX_SUMMARY, "Keep the summary to 500 characters.")
    if len(summary) < 3:
        raise AmbulanceError("Write what the crew said.")
    aid = db.execute("""INSERT INTO ambulance_arrivals(clinic_id, service, call_sign, prealert_at, prealert_by, expected_at, summary, status)
                        VALUES (?,?,?,?,?,?,?, 'expected')""", (cid, service, call_sign, to_str(now), user["id"], to_str(expected), summary)).lastrowid
    audit.log(db, cid, user["id"], "ambulance.prealert", "ambulance", aid, "")
    return aid


def arrive(db, clinic, user, arrival_id=None, service="", call_sign="", at=None, now=None):
    """The ambulance is outside the department: the handover clock starts. Without a pre-alert, a new record is made."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    if arrival_id is None:
        service, call_sign = _crew(service, call_sign)
        when = _time(at, now)
        aid = db.execute("""INSERT INTO ambulance_arrivals(clinic_id, service, call_sign, arrived_at, arrived_by, status) VALUES (?,?,?,?,?, 'arrived')""",
                         (cid, service, call_sign, to_str(when), user["id"])).lastrowid
    else:
        row = _get(db, cid, arrival_id)
        if row["status"] != "expected":
            raise AmbulanceError("Only an expected ambulance can arrive.")
        when = _time(at, now, row["prealert_at"], "The arrival cannot be before the pre-alert.")
        db.execute("UPDATE ambulance_arrivals SET arrived_at = ?, arrived_by = ?, status = 'arrived' WHERE id = ? AND clinic_id = ?",
                   (to_str(when), user["id"], row["id"], cid))
        aid = row["id"]
    audit.log(db, cid, user["id"], "ambulance.arrive", "ambulance", aid, "")
    return aid


def handover(db, clinic, user, arrival_id, visit_id, crew_name, at=None, now=None):
    """A clinician accepts the person from the crew, onto the emergency visit made for them."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    row = _get(db, cid, arrival_id)
    if row["status"] != "arrived":
        raise AmbulanceError("Record the arrival before the handover.")
    visit = V.get(db, cid, visit_id) if _id(visit_id) else None
    if not visit or visit["visit_type"] != "emergency" or visit["status"] != "in":
        raise AmbulanceError("Pick the emergency visit of the person brought in.")
    ep = episode(db, cid, visit["id"])
    if not ep or ep["arrival_mode"] != "ambulance":
        raise AmbulanceError("Register the person as arriving by ambulance first.")
    if db.execute("SELECT 1 FROM ambulance_arrivals WHERE clinic_id = ? AND visit_id = ?", (cid, visit["id"])).fetchone():
        raise AmbulanceError("That visit already has an ambulance handover.")
    crew_name = _words(crew_name, MAX_CREW, "Keep the crew member's name to 80 characters.")
    if len(crew_name) < 2:
        raise AmbulanceError("Name the crew member handing over.")
    when = _time(at, now, row["arrived_at"], "The handover cannot be before the ambulance arrived.")
    db.execute("""UPDATE ambulance_arrivals SET patient_id = ?, visit_id = ?, crew_name = ?, handed_over_at = ?, accepted_by = ?, status = 'handed_over'
                  WHERE id = ? AND clinic_id = ?""", (visit["patient_id"], visit["id"], crew_name, to_str(when), user["id"], row["id"], cid))
    audit.log(db, cid, user["id"], "ambulance.handover", "visit", visit["id"], "")


def cancel(db, clinic, user, arrival_id, reason, now=None):
    """An expected ambulance that will not come."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    row = _get(db, cid, arrival_id)
    if row["status"] != "expected":
        raise AmbulanceError("Only an expected ambulance can be cancelled.")
    if not isinstance(reason, str) or reason not in CANCEL_REASONS:
        raise AmbulanceError("Pick why the ambulance is not coming, from the list.")
    db.execute("UPDATE ambulance_arrivals SET status = 'cancelled', cancel_reason = ?, cancelled_at = ?, cancelled_by = ? WHERE id = ? AND clinic_id = ?",
               (reason, to_str(now), user["id"], row["id"], cid))
    audit.log(db, cid, user["id"], "ambulance.cancel", "ambulance", row["id"], reason)


def _minutes(a, b):
    return int((parse_dt(b) - parse_dt(a)).total_seconds() // 60)


def band(minutes):
    """Where a wait for handover stands against the limits: within 15 minutes, past 15, past 30 or past 60."""
    if minutes > SERIOUS_MINUTES:
        return "serious"
    if minutes > ESCALATE_MINUTES:
        return "escalate"
    if minutes > ACCEPT_MINUTES:
        return "late"
    return "ok"


def board(db, clinic, now=None):
    """Ambulances expected (soonest first) and ambulances waiting to hand over (longest wait first), with emergency visits that could take them."""
    cid, now = clinic["id"], _now(clinic, now)
    expected = [dict(r) for r in db.execute("SELECT * FROM ambulance_arrivals WHERE clinic_id = ? AND status = 'expected' ORDER BY expected_at, id",
                                            (cid,)).fetchall()]
    waiting = []
    for r in db.execute("SELECT * FROM ambulance_arrivals WHERE clinic_id = ? AND status = 'arrived' ORDER BY arrived_at, id", (cid,)).fetchall():
        d = dict(r)
        d["minutes"] = max(0, _minutes(r["arrived_at"], to_str(now)))
        d["band"] = band(d["minutes"])
        waiting.append(d)
    visits = db.execute("""SELECT v.id, p.first_name, p.last_name FROM visits v JOIN ed_episodes e ON e.visit_id = v.id AND e.clinic_id = v.clinic_id
                           JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                           WHERE v.clinic_id = ? AND v.visit_type = 'emergency' AND v.status = 'in' AND e.arrival_mode = 'ambulance'
                             AND NOT EXISTS (SELECT 1 FROM ambulance_arrivals a WHERE a.clinic_id = v.clinic_id AND a.visit_id = v.id)
                           ORDER BY v.id""", (cid,)).fetchall()
    return {"expected": expected, "waiting": waiting, "visits": visits}


def report(db, clinic, start, end):
    """Ambulances that arrived between two dates (at most a year apart): how many, how many were pre-alerted, the median minutes to handover, the
    share handed over within 15 minutes, how many went past 30 and past 60, and how many have not been handed over yet."""
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise AmbulanceError("Give both dates as 2026-12-31.")
    if last < first:
        raise AmbulanceError("The end date must not be before the start date.")
    if (last - first).days > 366:
        raise AmbulanceError("Pick a range of one year or less.")
    rows = db.execute("""SELECT * FROM ambulance_arrivals WHERE clinic_id = ? AND arrived_at IS NOT NULL AND substr(arrived_at, 1, 10) BETWEEN ? AND ?""",
                      (clinic["id"], first.isoformat(), last.isoformat())).fetchall()
    waits = [_minutes(r["arrived_at"], r["handed_over_at"]) for r in rows if r["handed_over_at"]]
    return {"arrived": len(rows), "prealerted": sum(1 for r in rows if r["prealert_at"]), "handed_over": len(waits),
            "median_minutes": median(waits) if waits else None,
            "within_15": round(100 * sum(1 for w in waits if w <= ACCEPT_MINUTES) / len(waits)) if waits else None,
            "over_30": sum(1 for w in waits if w > ESCALATE_MINUTES), "over_60": sum(1 for w in waits if w > SERIOUS_MINUTES),
            "not_handed_over": len(rows) - len(waits)}
