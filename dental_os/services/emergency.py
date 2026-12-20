"""Emergency department depth (version 0.86). Every emergency visit already has a triage level (0.80) and can have a bed (0.81). This adds the rest of
what an emergency department needs to run and to be measured:

  how the person arrived          walked in, ambulance, brought by police, sent by another clinic or doctor, other
  the complaint                   the visit's own reason (limited to 200 characters, cleared when the person is anonymised)
  re-triage                       the level can change, and every change is kept with a coded reason
  first clinician contact         who saw the person and when (once only)
  the decision                    home, admit, refer on or transfer, and when it was made (only after the person was seen)

The board shows who is waiting (sickest first, then the longest wait) and who has been seen, and marks anyone who has waited longer than the
Manchester Triage target for their level. The report gives, for a range of days, arrivals by level and mode, the wait to see a clinician, how
many were seen within the target, the length of stay, the four hour figure, and how many left without being seen or were admitted.
The decision to admit does not admit anyone: the stay is still started with Admit on the visit (services/visits.py).
Audit entries say what happened and never carry the words typed into the complaint.

Version 0.130 adds, on top of that: a clinic's own waiting targets by triage level (the Manchester ones until the clinic sets its own), the time of a
senior review and of the request for a bed (recorded once each), and a coded reason for a stay of more than four hours. The board and the report use
the clinic's targets and show the new times; the report counts the stays over four hours, how many have a reason, and two more medians.

0.136, readings at triage: the board shows each person's latest set of readings recorded on the nursing page for this visit (the National Early
Warning Score 2, NEWS2, and its risk level), marks an adult waiting with no readings yet, and marks a person whose latest score is high (7 or more,
an emergency response under NEWS2) while their triage level is 3, 4 or 5, as a prompt to look at the triage level again. NEWS2 is for adults
(16 and over), so children get no score and no mark. The report adds how many arrivals had readings and the median time from arrival to the first
set."""
import math
import statistics

from . import audit, visits as V
from .timeutil import now_local, parse_date, parse_dt, to_str

ARRIVAL_MODES = {"walk_in": "Walked in", "ambulance": "Ambulance", "police": "Brought by police", "referred": "Sent by another clinic or doctor",
                 "other": "Other"}
ARRIVAL_WORDS = dict(ARRIVAL_MODES, unknown="Not recorded")          # 'unknown' is only for emergency visits made before 0.86
RETRIAGE_REASONS = {"worse": "Got worse", "better": "Got better", "new_information": "New information", "error": "The first level was wrong"}
DECISIONS = {"home": "Go home", "admit": "Admit", "refer": "Refer on", "transfer": "Transfer"}
# The longest a person at each triage level should wait to see a clinician, in minutes (Manchester Triage System).
TARGET_MINUTES = {1: 0, 2: 10, 3: 60, 4: 120, 5: 240}
FOUR_HOURS = 240
MAX_TARGET = 1440                       # a clinic may set a target of up to a day
BREACH_REASONS = {"waiting_bed": "Waiting for a bed", "waiting_specialist": "Waiting for a specialist review", "waiting_results": "Waiting for test results",
                  "busy": "The department was very busy", "patient_delay": "Delay caused by the person or their family", "other": "Another reason"}
MAX_DAYS = 366
TIME_HELP = "Give the time as 2026-12-31 14:30."


class EmergencyError(Exception):
    pass


def _now(clinic, now):
    return now or now_local(clinic["timezone"])


def _level(value):
    try:
        return V._triage(value)
    except V.VisitError as exc:
        raise EmergencyError(str(exc))


def _provider(db, cid, provider_id):
    if not provider_id:
        return None
    if not isinstance(provider_id, int) or not db.execute("SELECT 1 FROM providers WHERE id = ? AND clinic_id = ?", (provider_id, cid)).fetchone():
        raise EmergencyError("That clinician was not found in this clinic.")
    return provider_id


def _here(db, clinic, vid):
    """The emergency visit that is going on, or the reason there is none."""
    row = V.get(db, clinic["id"], vid)
    if not row:
        raise EmergencyError("That visit was not found.")
    if row["visit_type"] != "emergency" or row["status"] != "in":
        raise EmergencyError("Only an emergency visit that is going on can be changed here.")
    return row


def get(db, cid, vid):
    """The episode of one emergency visit, or None (an emergency visit made before 0.86 has none until something is recorded)."""
    return db.execute("SELECT * FROM ed_episodes WHERE visit_id = ? AND clinic_id = ?", (vid, cid)).fetchone() if isinstance(vid, int) else None


def _ensure(db, row):
    """The episode row for a visit, made now (arrival 'unknown') when the visit began before this version."""
    ep = get(db, row["clinic_id"], row["id"])
    if ep:
        return ep
    db.execute("INSERT INTO ed_episodes(clinic_id, patient_id, visit_id) VALUES (?,?,?)", (row["clinic_id"], row["patient_id"], row["id"]))
    return get(db, row["clinic_id"], row["id"])


def targets(db, cid):
    """The clinic's target for waiting to be seen at each triage level, in minutes: its own where it has set one, the Manchester one otherwise."""
    out = dict(TARGET_MINUTES)
    for r in db.execute("SELECT level, minutes FROM ed_targets WHERE clinic_id = ?", (cid,)).fetchall():
        out[r["level"]] = r["minutes"]
    return out


def _target(value):
    """One target typed or sent: a whole number of minutes from 0 to 1440."""
    if isinstance(value, str):
        value = value.strip()
        if value == "":
            raise EmergencyError("Give a target in minutes for every triage level.")
        value = int(value) if value.isascii() and value.isdigit() and len(value) < 6 else None
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= MAX_TARGET:
        raise EmergencyError("A target is a whole number of minutes, from 0 to 1440.")
    return value


def set_targets(db, clinic, user, values):
    """Keep the clinic's own targets. Every level needs one, and a less urgent level cannot have a shorter target than a more urgent one."""
    cid = clinic["id"]
    values = values if isinstance(values, dict) else {}
    chosen = {}
    for level in sorted(TARGET_MINUTES):
        if values.get(level) is None and level not in values:
            raise EmergencyError("Give a target in minutes for every triage level.")
        chosen[level] = _target(values[level])
    ordered = [chosen[level] for level in sorted(chosen)]
    if any(later < earlier for earlier, later in zip(ordered, ordered[1:])):
        raise EmergencyError("A less urgent level cannot have a shorter target than a more urgent one.")
    for level, minutes in chosen.items():
        db.execute("""INSERT INTO ed_targets(clinic_id, level, minutes) VALUES (?,?,?)
                      ON CONFLICT(clinic_id, level) DO UPDATE SET minutes = excluded.minutes, updated_at = datetime('now')""", (cid, level, minutes))
    audit.log(db, cid, user["id"], "ed.targets", "clinic", cid, ",".join(str(m) for m in ordered))


def reset_targets(db, clinic, user):
    """Go back to the Manchester targets."""
    cid = clinic["id"]
    db.execute("DELETE FROM ed_targets WHERE clinic_id = ?", (cid,))
    audit.log(db, cid, user["id"], "ed.targets_reset", "clinic", cid, "Manchester targets")


def milestones(db, cid, vid):
    """The senior review, bed request and long-stay reason of one emergency visit, or None when none was recorded."""
    return db.execute("SELECT * FROM ed_milestones WHERE visit_id = ? AND clinic_id = ?", (vid, cid)).fetchone() if isinstance(vid, int) else None


def _ensure_milestones(db, row):
    m = milestones(db, row["clinic_id"], row["id"])
    if m:
        return m
    db.execute("INSERT INTO ed_milestones(clinic_id, visit_id) VALUES (?,?)", (row["clinic_id"], row["id"]))
    return milestones(db, row["clinic_id"], row["id"])


def _when(at, now, floor, too_early):
    """The time typed (or now), checked against the earliest it can be and against the future."""
    if at in (None, ""):
        when = now
    else:
        try:
            when = parse_dt(str(at).strip().replace("T", " ")[:16])
        except ValueError:
            raise EmergencyError(TIME_HELP)
    if when < parse_dt(floor):
        raise EmergencyError(too_early)
    if when > now:
        raise EmergencyError("The time cannot be in the future.")
    return when


def register(db, clinic, user, pid, triage_level, arrival_mode, complaint="", provider_id=None, now=None):
    """A person arrives in the emergency department: the visit is made here now with its triage level, and the episode with how they arrived."""
    cid, now = clinic["id"], _now(clinic, now)
    if not isinstance(arrival_mode, str) or arrival_mode not in ARRIVAL_MODES:
        raise EmergencyError("Pick how the person arrived, from the list.")
    provider_id = _provider(db, cid, provider_id)
    try:
        vid = V.arrive(db, clinic, user["id"], pid, "emergency", reason=complaint, provider_id=provider_id, triage_level=triage_level, now=now)
    except V.VisitError as exc:
        raise EmergencyError(str(exc))
    row = V.get(db, cid, vid)
    db.execute("INSERT INTO ed_episodes(clinic_id, patient_id, visit_id, arrival_mode) VALUES (?,?,?,?)", (cid, row["patient_id"], vid, arrival_mode))
    audit.log(db, cid, user["id"], "ed.register", "visit", vid, f"level {row['triage_level']}, {arrival_mode}")
    return vid


def retriage(db, clinic, user, vid, new_level, reason_code, now=None):
    """Change the triage level of a person who is here. The change and its coded reason are kept. Returns the id of the change."""
    cid, now = clinic["id"], _now(clinic, now)
    row = _here(db, clinic, vid)
    level = _level(new_level)
    if not isinstance(reason_code, str) or reason_code not in RETRIAGE_REASONS:
        raise EmergencyError("Pick why the level changed, from the list.")
    if level == row["triage_level"]:
        raise EmergencyError("The person already has that triage level.")
    _ensure(db, row)
    change = db.execute("""INSERT INTO ed_triage_changes(clinic_id, visit_id, from_level, to_level, reason_code, changed_by, changed_at)
                           VALUES (?,?,?,?,?,?,?)""", (cid, vid, row["triage_level"], level, reason_code, user["id"], to_str(now))).lastrowid
    db.execute("UPDATE visits SET triage_level = ?, updated_at = datetime('now') WHERE id = ? AND clinic_id = ?", (level, vid, cid))
    audit.log(db, cid, user["id"], "ed.retriage", "visit", vid, f"{row['triage_level']} to {level}, {reason_code}")
    return change


def see(db, clinic, user, vid, provider_id=None, at=None, now=None):
    """A clinician sees the person for the first time. Recorded once: the first is kept."""
    cid, now = clinic["id"], _now(clinic, now)
    row = _here(db, clinic, vid)
    ep = get(db, cid, vid)
    if ep and ep["seen_at"]:
        raise EmergencyError("A clinician has already seen this person.")
    provider_id = _provider(db, cid, provider_id) or row["provider_id"]
    if not provider_id:
        raise EmergencyError("Say which clinician saw the person.")
    when = _when(at, now, row["arrived_at"], "The time cannot be before the person arrived.")
    ep = _ensure(db, row)
    db.execute("""UPDATE ed_episodes SET seen_at = ?, seen_by_provider_id = ?, seen_recorded_by = ?, updated_at = datetime('now')
                  WHERE id = ? AND clinic_id = ?""", (to_str(when), provider_id, user["id"], ep["id"], cid))
    audit.log(db, cid, user["id"], "ed.seen", "visit", vid, "first clinician contact")


def decide(db, clinic, user, vid, decision, at=None, now=None):
    """The decision about what happens next. Only after the person was seen, and not before that time. It can be changed while they are here."""
    cid, now = clinic["id"], _now(clinic, now)
    _here(db, clinic, vid)
    ep = get(db, cid, vid)
    if not ep or not ep["seen_at"]:
        raise EmergencyError("Record that a clinician has seen the person first.")
    if not isinstance(decision, str) or decision not in DECISIONS:
        raise EmergencyError("Pick the decision from the list.")
    m = milestones(db, cid, vid)
    if decision != "admit" and ep["decision"] == "admit" and m and m["bed_requested_at"]:
        raise EmergencyError("A bed has been requested, so the decision cannot change from admit.")
    when = _when(at, now, ep["seen_at"], "The decision cannot come before the person was seen.")
    db.execute("UPDATE ed_episodes SET decision = ?, decision_at = ?, updated_at = datetime('now') WHERE id = ? AND clinic_id = ?",
               (decision, to_str(when), ep["id"], cid))
    audit.log(db, cid, user["id"], "ed.decide", "visit", vid, decision)


def senior_review(db, clinic, user, vid, provider_id, at=None, now=None):
    """A senior clinician reviews the person. Only after the person was seen, not before that time, and recorded once: the first is kept."""
    cid, now = clinic["id"], _now(clinic, now)
    row = _here(db, clinic, vid)
    ep = get(db, cid, vid)
    if not ep or not ep["seen_at"]:
        raise EmergencyError("Record that a clinician has seen the person first.")
    m = milestones(db, cid, vid)
    if m and m["senior_review_at"]:
        raise EmergencyError("A senior review has already been recorded for this person.")
    provider_id = _provider(db, cid, provider_id)
    if not provider_id:
        raise EmergencyError("Say which clinician gave the review.")
    when = _when(at, now, ep["seen_at"], "The review cannot come before the person was seen.")
    m = _ensure_milestones(db, row)
    db.execute("""UPDATE ed_milestones SET senior_review_at = ?, senior_review_provider_id = ?, senior_review_recorded_by = ?, updated_at = datetime('now')
                  WHERE id = ? AND clinic_id = ?""", (to_str(when), provider_id, user["id"], m["id"], cid))
    audit.log(db, cid, user["id"], "ed.senior", "visit", vid, "senior review")


def request_bed(db, clinic, user, vid, at=None, now=None):
    """A bed is requested for a person the decision is to admit. Not before the decision, and recorded once: the first is kept."""
    cid, now = clinic["id"], _now(clinic, now)
    row = _here(db, clinic, vid)
    ep = get(db, cid, vid)
    if not ep or ep["decision"] != "admit":
        raise EmergencyError("A bed can only be requested after the decision is to admit.")
    m = milestones(db, cid, vid)
    if m and m["bed_requested_at"]:
        raise EmergencyError("A bed has already been requested for this person.")
    when = _when(at, now, ep["decision_at"], "The request cannot come before the decision to admit.")
    m = _ensure_milestones(db, row)
    db.execute("UPDATE ed_milestones SET bed_requested_at = ?, bed_requested_by = ?, updated_at = datetime('now') WHERE id = ? AND clinic_id = ?",
               (to_str(when), user["id"], m["id"], cid))
    audit.log(db, cid, user["id"], "ed.bed", "visit", vid, "bed requested")


def record_breach(db, clinic, user, vid, reason_code, now=None):
    """The reason a finished emergency stay lasted more than four hours. It can be changed, and every change is logged with its code."""
    cid, now = clinic["id"], _now(clinic, now)
    row = V.get(db, cid, vid)
    if not row:
        raise EmergencyError("That visit was not found.")
    if row["visit_type"] != "emergency" or row["status"] != "finished" or not row["arrived_at"] or not row["ended_at"]:
        raise EmergencyError("Only a finished emergency visit can be given a reason.")
    if _minutes(parse_dt(row["arrived_at"]), parse_dt(row["ended_at"])) <= FOUR_HOURS:
        raise EmergencyError("The stay was four hours or less, so no reason is needed.")
    if not isinstance(reason_code, str) or reason_code not in BREACH_REASONS:
        raise EmergencyError("Pick the reason from the list.")
    m = _ensure_milestones(db, row)
    db.execute("""UPDATE ed_milestones SET breach_reason = ?, breach_recorded_by = ?, breach_recorded_at = ?, updated_at = datetime('now')
                  WHERE id = ? AND clinic_id = ?""", (reason_code, user["id"], to_str(now), m["id"], cid))
    audit.log(db, cid, user["id"], "ed.breach", "visit", vid, reason_code)


_BOARD = """SELECT v.id, v.patient_id, v.status, v.visit_type, v.reason, v.triage_level, v.arrived_at, p.first_name, p.last_name, p.dob,
                   COALESCE(e.arrival_mode, 'unknown') AS arrival_mode, e.seen_at, COALESCE(e.decision, '') AS decision, e.decision_at,
                   sp.name AS seen_by, b.label AS bed, w.name AS ward, m.senior_review_at, m.bed_requested_at
            FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
            LEFT JOIN ed_episodes e ON e.visit_id = v.id AND e.clinic_id = v.clinic_id
            LEFT JOIN ed_milestones m ON m.visit_id = v.id AND m.clinic_id = v.clinic_id
            LEFT JOIN providers sp ON sp.id = e.seen_by_provider_id
            LEFT JOIN bed_stays bs ON bs.visit_id = v.id AND bs.clinic_id = v.clinic_id AND bs.ended_at IS NULL
            LEFT JOIN beds b ON b.id = bs.bed_id LEFT JOIN wards w ON w.id = b.ward_id
            WHERE v.clinic_id = ? AND v.visit_type = 'emergency' AND v.status = 'in'
            ORDER BY v.triage_level, v.arrived_at, v.id"""


def _minutes(start, end):
    return int((end - start).total_seconds() // 60)


HIGH_SCORE_LEVEL = "high"


def _latest_reading(db, cid, visit_id):
    return db.execute("""SELECT taken_at, news_score, news_level FROM nursing_observations WHERE clinic_id = ? AND visit_id = ? AND void_reason = ''
                         ORDER BY taken_at DESC, id DESC LIMIT 1""", (cid, visit_id)).fetchone()


def board(db, clinic, now=None):
    """Who is in the emergency department now. Those waiting to be seen come first (sickest, then longest wait), then those already seen."""
    cid, now = clinic["id"], _now(clinic, now)
    waiting, seen = [], []
    goal = targets(db, cid)
    for r in db.execute(_BOARD, (cid,)).fetchall():
        r = dict(r)
        arrived = parse_dt(r["arrived_at"])
        r["waiting_min"] = max(0, _minutes(arrived, now))
        r["over_4h"] = r["waiting_min"] > FOUR_HOURS
        r["target_min"] = goal[r["triage_level"]]
        from . import nursing
        reading = _latest_reading(db, cid, r["id"])
        r["news"] = dict(reading) if reading else None
        r["adult"] = nursing.is_adult(r, now.date())
        r["no_readings"] = r["adult"] and reading is None
        r["news_check"] = bool(reading) and reading["news_level"] == HIGH_SCORE_LEVEL and r["triage_level"] >= 3
        if r["seen_at"]:
            r["seen_min"] = max(0, _minutes(arrived, parse_dt(r["seen_at"])))
            r["over_target"] = False
            seen.append(r)
        else:
            r["seen_min"] = None
            r["over_target"] = r["waiting_min"] > r["target_min"]
            waiting.append(r)
    return {"waiting": waiting, "seen": seen, "total": len(waiting) + len(seen), "waiting_count": len(waiting), "seen_count": len(seen),
            "over_count": sum(1 for r in waiting if r["over_target"]),
            "no_readings_count": sum(1 for r in waiting if r["no_readings"]), "check_count": sum(1 for r in waiting + seen if r["news_check"]),
            "over_4h_count": sum(1 for r in waiting + seen if r["over_4h"])}


def _day(text):
    try:
        day = parse_date(text) if isinstance(text, str) else None
    except ValueError:
        day = None
    if day is None or day.isoformat() != text:
        raise EmergencyError("Give both dates as 2026-12-31.")
    return day


def _pct(part, whole):
    return round(part * 100.0 / whole, 1) if whole else None


def _median(values):
    return statistics.median(values) if values else None


def _nearest_rank(values, share):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def report(db, clinic, start, end):
    """Figures for every emergency arrival from the first day to the last day, both included, by the day the person arrived."""
    cid = clinic["id"]
    first, last = _day(start), _day(end)
    if first > last:
        raise EmergencyError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise EmergencyError("Pick a range of one year or less.")
    rows = db.execute("""SELECT v.id, v.triage_level, v.arrived_at, v.ended_at, v.status, v.disposition, COALESCE(e.arrival_mode, 'unknown') AS arrival_mode,
                                e.seen_at, e.decision_at, m.senior_review_at, m.bed_requested_at, COALESCE(m.breach_reason, '') AS breach_reason,
                                COALESCE((SELECT c.from_level FROM ed_triage_changes c WHERE c.visit_id = v.id ORDER BY c.id LIMIT 1), v.triage_level) AS first_level
                         FROM visits v LEFT JOIN ed_episodes e ON e.visit_id = v.id AND e.clinic_id = v.clinic_id
                         LEFT JOIN ed_milestones m ON m.visit_id = v.id AND m.clinic_id = v.clinic_id
                         WHERE v.clinic_id = ? AND v.visit_type = 'emergency' AND v.arrived_at IS NOT NULL
                           AND substr(v.arrived_at, 1, 10) BETWEEN ? AND ?""", (cid, start, end)).fetchall()
    by_level = {level: 0 for level in V.TRIAGE}
    by_mode = {mode: 0 for mode in ARRIVAL_WORDS}
    waits, in_target, stays, within_4h, left_unseen, admitted = [], 0, [], 0, 0, 0
    goal = targets(db, cid)
    senior, beds, breaches = [], [], {k: 0 for k in BREACH_REASONS}
    breached = explained = 0
    to_first = []
    for r in rows:
        first = db.execute("SELECT MIN(taken_at) FROM nursing_observations WHERE clinic_id = ? AND visit_id = ? AND void_reason = ''",
                           (cid, r["id"])).fetchone()[0]
        if first:
            to_first.append(max(0, _minutes(parse_dt(r["arrived_at"]), parse_dt(first))))
        by_level[r["first_level"]] += 1
        by_mode[r["arrival_mode"]] += 1
        arrived = parse_dt(r["arrived_at"])
        if r["seen_at"]:
            wait = max(0, _minutes(arrived, parse_dt(r["seen_at"])))
            waits.append(wait)
            in_target += wait <= goal[r["first_level"]]
        if r["senior_review_at"]:
            senior.append(max(0, _minutes(arrived, parse_dt(r["senior_review_at"]))))
        if r["bed_requested_at"] and r["decision_at"]:
            beds.append(max(0, _minutes(parse_dt(r["decision_at"]), parse_dt(r["bed_requested_at"]))))
        if r["status"] == "finished":
            stay = _minutes(arrived, parse_dt(r["ended_at"]))
            stays.append(stay)
            within_4h += stay <= FOUR_HOURS
            if stay > FOUR_HOURS:
                breached += 1
                if r["breach_reason"] in breaches:
                    explained += 1
                    breaches[r["breach_reason"]] += 1
            left_unseen += r["disposition"] == "left_without_being_seen"
            admitted += r["disposition"] == "admitted"
    arrivals, finished = len(rows), len(stays)
    return {"start": start, "end": end, "arrivals": arrivals, "by_level": by_level, "by_mode": by_mode,
            "seen": len(waits), "door_to_seen_median": _median(waits), "door_to_seen_p90": _nearest_rank(waits, 0.9), "seen_in_target_pct": _pct(in_target, len(waits)),
            "finished": finished, "stay_median": _median(stays), "within_4h_pct": _pct(within_4h, finished),
            "left_unseen": left_unseen, "left_unseen_pct": _pct(left_unseen, arrivals), "admitted": admitted, "admitted_pct": _pct(admitted, finished),
            "targets": goal, "breaches": breached, "breaches_explained": explained, "breaches_unexplained": breached - explained, "breach_reasons": breaches,
            "senior_reviews": len(senior), "senior_review_median": _median(senior), "bed_requests": len(beds), "bed_request_median": _median(beds),
            "with_readings": len(to_first), "with_readings_pct": _pct(len(to_first), arrivals), "to_first_reading_median": _median(to_first)}


def for_patient(db, cid, pid, limit=100):
    """One person's emergency visits, newest first, with how they arrived, who saw them, the decision, and how many times the level changed."""
    rows = db.execute("""SELECT v.id, v.status, v.reason, v.triage_level, v.arrived_at, v.ended_at, v.disposition, COALESCE(e.arrival_mode, 'unknown') AS arrival_mode,
                                e.seen_at, COALESCE(e.decision, '') AS decision, e.decision_at, sp.name AS seen_by,
                                m.senior_review_at, m.bed_requested_at, COALESCE(m.breach_reason, '') AS breach_reason,
                                (SELECT COUNT(*) FROM ed_triage_changes c WHERE c.visit_id = v.id) AS changes
                         FROM visits v LEFT JOIN ed_episodes e ON e.visit_id = v.id AND e.clinic_id = v.clinic_id
                         LEFT JOIN ed_milestones m ON m.visit_id = v.id AND m.clinic_id = v.clinic_id
                         LEFT JOIN providers sp ON sp.id = e.seen_by_provider_id
                         WHERE v.clinic_id = ? AND v.patient_id = ? AND v.visit_type = 'emergency' AND v.arrived_at IS NOT NULL
                         ORDER BY v.arrived_at DESC, v.id DESC LIMIT ?""", (cid, pid, limit)).fetchall()
    out = []
    for r in rows:
        r = dict(r)
        r["stay_min"] = _minutes(parse_dt(r["arrived_at"]), parse_dt(r["ended_at"])) if r["status"] == "finished" and r["ended_at"] else None
        r["over_4h"] = r["stay_min"] is not None and r["stay_min"] > FOUR_HOURS
        out.append(r)
    return out


def changes(db, cid, vid):
    """Every change of triage level of one visit, oldest first."""
    return db.execute("""SELECT c.*, u.display_name AS changed_by_name FROM ed_triage_changes c LEFT JOIN users u ON u.id = c.changed_by
                         WHERE c.clinic_id = ? AND c.visit_id = ? ORDER BY c.id""", (cid, vid)).fetchall()
