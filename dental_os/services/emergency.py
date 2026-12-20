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

0.136, readings at triage: the board shows each person's latest set of readings recorded on the nursing page for this visit (the National Early
Warning Score 2, NEWS2, and its risk level), marks an adult waiting with no readings yet, and marks a person whose latest score is high (7 or more,
an emergency response under NEWS2) while their triage level is 3, 4 or 5, as a prompt to look at the triage level again. NEWS2 is for adults
(16 and over), so children get no score and no mark. The report adds how many arrivals had readings and the median time from arrival to the first
set.

0.137, four-hour breaches: the board marks anyone who has been in the department for more than four hours, and a clinician records why a stay went
past four hours, from the clinic's list of reasons (waiting for a bed, for a specialist, for test results, for transport, kept for a clinical
reason, or other). The report counts stays over four hours by reason, and those with no reason yet. The list is this clinic's own, made for its
reviews; it is not a national list."""
import math
import statistics

from . import audit, visits as V
from .timeutil import now_local, parse_date, parse_dt, to_str

ARRIVAL_MODES = {"walk_in": "Walked in", "ambulance": "Ambulance", "police": "Brought by police", "referred": "Sent by another clinic or doctor",
                 "other": "Other"}
ARRIVAL_WORDS = dict(ARRIVAL_MODES, unknown="Not recorded")          # 'unknown' is only for emergency visits made before 0.86
RETRIAGE_REASONS = {"worse": "Got worse", "better": "Got better", "new_information": "New information", "error": "The first level was wrong"}
BREACH_REASONS = {"bed": "Waiting for a bed", "specialist": "Waiting for a specialist", "results": "Waiting for test results",
                  "transport": "Waiting for transport or a transfer", "clinical": "Kept for a clinical reason", "other": "Other"}
DECISIONS = {"home": "Go home", "admit": "Admit", "refer": "Refer on", "transfer": "Transfer"}
# The longest a person at each triage level should wait to see a clinician, in minutes (Manchester Triage System).
TARGET_MINUTES = {1: 0, 2: 10, 3: 60, 4: 120, 5: 240}
FOUR_HOURS = 240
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
    when = _when(at, now, ep["seen_at"], "The decision cannot come before the person was seen.")
    db.execute("UPDATE ed_episodes SET decision = ?, decision_at = ?, updated_at = datetime('now') WHERE id = ? AND clinic_id = ?",
               (decision, to_str(when), ep["id"], cid))
    audit.log(db, cid, user["id"], "ed.decide", "visit", vid, decision)


def set_breach(db, clinic, user, vid, reason, now=None):
    """Record why an emergency stay went past four hours. The stay must be over four hours: to its end, or to now while the person is here.
    The reason can be changed."""
    cid, now = clinic["id"], _now(clinic, now)
    row = V.get(db, cid, vid)
    if not row or row["visit_type"] != "emergency" or not row["arrived_at"]:
        raise EmergencyError("That visit was not found.")
    if not isinstance(reason, str) or reason not in BREACH_REASONS:
        raise EmergencyError("Pick why the stay went past four hours, from the list.")
    if row["status"] == "in":
        end = now
    elif row["status"] == "finished" and row["ended_at"]:
        end = parse_dt(row["ended_at"])
    else:
        raise EmergencyError("That visit was not found.")
    if _minutes(parse_dt(row["arrived_at"]), end) <= FOUR_HOURS:
        raise EmergencyError("A reason is only for a stay of more than four hours.")
    ep = _ensure(db, row)
    db.execute("UPDATE ed_episodes SET breach_reason = ?, updated_at = datetime('now') WHERE id = ? AND clinic_id = ?", (reason, ep["id"], cid))
    audit.log(db, cid, user["id"], "ed.breach", "visit", vid, reason)


_BOARD = """SELECT v.id, v.patient_id, v.status, v.visit_type, v.reason, v.triage_level, v.arrived_at, p.first_name, p.last_name, p.dob,
                   COALESCE(e.arrival_mode, 'unknown') AS arrival_mode, e.seen_at, COALESCE(e.decision, '') AS decision, e.decision_at,
                   COALESCE(e.breach_reason, '') AS breach_reason, sp.name AS seen_by, b.label AS bed, w.name AS ward
            FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
            LEFT JOIN ed_episodes e ON e.visit_id = v.id AND e.clinic_id = v.clinic_id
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
    for r in db.execute(_BOARD, (cid,)).fetchall():
        r = dict(r)
        arrived = parse_dt(r["arrived_at"])
        r["waiting_min"] = max(0, _minutes(arrived, now))
        r["target_min"] = TARGET_MINUTES[r["triage_level"]]
        from . import nursing
        reading = _latest_reading(db, cid, r["id"])
        r["news"] = dict(reading) if reading else None
        r["adult"] = nursing.is_adult(r, now.date())
        r["no_readings"] = r["adult"] and reading is None
        r["over_4h"] = r["waiting_min"] > FOUR_HOURS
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
                                e.seen_at, COALESCE(e.breach_reason, '') AS breach_reason,
                                COALESCE((SELECT c.from_level FROM ed_triage_changes c WHERE c.visit_id = v.id ORDER BY c.id LIMIT 1), v.triage_level) AS first_level
                         FROM visits v LEFT JOIN ed_episodes e ON e.visit_id = v.id AND e.clinic_id = v.clinic_id
                         WHERE v.clinic_id = ? AND v.visit_type = 'emergency' AND v.arrived_at IS NOT NULL
                           AND substr(v.arrived_at, 1, 10) BETWEEN ? AND ?""", (cid, start, end)).fetchall()
    by_level = {level: 0 for level in V.TRIAGE}
    by_mode = {mode: 0 for mode in ARRIVAL_WORDS}
    waits, in_target, stays, within_4h, left_unseen, admitted = [], 0, [], 0, 0, 0
    to_first = []
    breaches = {k: 0 for k in BREACH_REASONS}
    breaches[""] = 0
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
            in_target += wait <= TARGET_MINUTES[r["first_level"]]
        if r["status"] == "finished":
            stay = _minutes(arrived, parse_dt(r["ended_at"]))
            stays.append(stay)
            within_4h += stay <= FOUR_HOURS
            if stay > FOUR_HOURS:
                breaches[r["breach_reason"] if r["breach_reason"] in BREACH_REASONS else ""] += 1
            left_unseen += r["disposition"] == "left_without_being_seen"
            admitted += r["disposition"] == "admitted"
    arrivals, finished = len(rows), len(stays)
    return {"start": start, "end": end, "arrivals": arrivals, "by_level": by_level, "by_mode": by_mode,
            "seen": len(waits), "door_to_seen_median": _median(waits), "door_to_seen_p90": _nearest_rank(waits, 0.9), "seen_in_target_pct": _pct(in_target, len(waits)),
            "finished": finished, "stay_median": _median(stays), "within_4h_pct": _pct(within_4h, finished),
            "left_unseen": left_unseen, "left_unseen_pct": _pct(left_unseen, arrivals), "admitted": admitted, "admitted_pct": _pct(admitted, finished),
            "with_readings": len(to_first), "with_readings_pct": _pct(len(to_first), arrivals), "to_first_reading_median": _median(to_first),
            "over_4h": finished - within_4h, "breaches": {k: v for k, v in breaches.items() if k}, "breach_unexplained": breaches[""]}


def for_patient(db, cid, pid, limit=100):
    """One person's emergency visits, newest first, with how they arrived, who saw them, the decision, and how many times the level changed."""
    rows = db.execute("""SELECT v.id, v.status, v.reason, v.triage_level, v.arrived_at, v.ended_at, v.disposition, COALESCE(e.arrival_mode, 'unknown') AS arrival_mode,
                                e.seen_at, COALESCE(e.decision, '') AS decision, e.decision_at, sp.name AS seen_by,
                                COALESCE(e.breach_reason, '') AS breach_reason,
                                (SELECT COUNT(*) FROM ed_triage_changes c WHERE c.visit_id = v.id) AS changes
                         FROM visits v LEFT JOIN ed_episodes e ON e.visit_id = v.id AND e.clinic_id = v.clinic_id
                         LEFT JOIN providers sp ON sp.id = e.seen_by_provider_id
                         WHERE v.clinic_id = ? AND v.patient_id = ? AND v.visit_type = 'emergency' AND v.arrived_at IS NOT NULL
                         ORDER BY v.arrived_at DESC, v.id DESC LIMIT ?""", (cid, pid, limit)).fetchall()
    out = [dict(r) for r in rows]
    for r in out:
        end = parse_dt(r["ended_at"]) if r["status"] == "finished" and r["ended_at"] else None
        r["over_4h"] = bool(end) and _minutes(parse_dt(r["arrived_at"]), end) > FOUR_HOURS
    return out


def changes(db, cid, vid):
    """Every change of triage level of one visit, oldest first."""
    return db.execute("""SELECT c.*, u.display_name AS changed_by_name FROM ed_triage_changes c LEFT JOIN users u ON u.id = c.changed_by
                         WHERE c.clinic_id = ? AND c.visit_id = ? ORDER BY c.id""", (cid, vid)).fetchall()
