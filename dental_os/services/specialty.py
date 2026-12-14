"""Specialty clinics (version 0.96): outpatient clinics for one specialty, the referrals sent to them, and their waiting lists.

A manager sets up the clinics a hospital runs, such as eye, ENT or antenatal, each with one specialty and a target for how many days a
person should wait from referral to being seen, one target for routine referrals and a shorter one for urgent ones.

A clinician refers a person to a clinic with a priority and a reason. The referral then moves through these steps:

  waiting   the clinic has not looked at it yet
  accepted  a dentist or manager accepted it (and may have changed the priority); it now waits for a date
  booked    a date is set, as a planned outpatient visit (services/visits.py)
  closed    the person came, the visit is finished and an outcome is recorded
  declined  a dentist or manager turned it down, with a reason from a fixed list
  cancelled it is no longer needed, with a reason from a fixed list; a planned visit for it is cancelled too

If the planned visit is cancelled or missed, the referral can be booked again. Days are counted in calendar days from the day of the
referral to the day the person arrived for the visit. A person has at most one open referral to the same clinic.
Audit entries say what happened and never carry the words typed for a reason."""
import math
import statistics
from datetime import timedelta

from . import audit, patients as P, visits as V
from .timeutil import now_local, parse_date, parse_dt, to_str

SPECIALTIES = {"general_medicine": "General medicine", "paediatrics": "Paediatrics", "obstetrics": "Obstetrics and gynaecology",
               "general_surgery": "General surgery", "orthopaedics": "Orthopaedics", "ent": "Ear, nose and throat",
               "ophthalmology": "Eye", "dermatology": "Skin", "cardiology": "Heart", "diabetes": "Diabetes and hormones",
               "mental_health": "Mental health", "physiotherapy": "Physiotherapy", "maxillofacial": "Oral and maxillofacial surgery",
               "other": "Other"}
PRIORITIES = {"urgent": "Urgent", "routine": "Routine"}
STATUS_WORDS = {"waiting": "Waiting to be looked at", "accepted": "Accepted, waiting for a date", "booked": "Booked",
                "closed": "Seen", "declined": "Declined", "cancelled": "Cancelled"}
DECLINE_REASONS = {"wrong_clinic": "Sent to the wrong clinic", "not_needed": "Specialist care is not needed",
                   "more_information": "More information is needed first", "person_declined": "The person does not want it"}
CANCEL_REASONS = {"no_longer_needed": "No longer needed", "moved_away": "The person moved away", "duplicate": "Sent twice by mistake",
                  "person_declined": "The person does not want it"}
OUTCOMES = {"follow_up": "Follow-up in this clinic", "discharged": "Discharged back to the referrer", "admitted": "Admitted",
            "referred_on": "Referred on to another clinic"}
OPEN = ("waiting", "accepted", "booked")
MAX_REASON = 500
MAX_DAYS = 366


class SpecialtyError(Exception):
    pass


def _is_id(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _now(clinic, now):
    return now or now_local(clinic["timezone"])


def _decider(user):
    if user["role"] not in ("dentist", "manager"):
        raise SpecialtyError("Only a dentist or a manager can accept or decline a referral.")


# ------------------------------------------------------------------------------------------------------------------------------ clinics
def clinics(db, cid, active_only=False):
    sql = "SELECT * FROM specialty_clinics WHERE clinic_id = ?" + (" AND active = 1" if active_only else "") + " ORDER BY name, id"
    return db.execute(sql, (cid,)).fetchall()


def get_clinic(db, cid, sc_id):
    if not _is_id(sc_id):
        return None
    return db.execute("SELECT * FROM specialty_clinics WHERE id = ? AND clinic_id = ?", (sc_id, cid)).fetchone()


def _days(text, what):
    text = str(text).strip() if text is not None else ""
    if not (text.isascii() and text.isdigit()) or not 1 <= int(text) <= 365:
        raise SpecialtyError("Give each target as a whole number of days from 1 to 365.")
    return int(text)


def save_clinic(db, clinic, user_id, sc_id, code, name, specialty, routine_days, urgent_days, active=True):
    """Add a specialty clinic (sc_id None) or change one. Returns its id."""
    cid = clinic["id"]
    code = code.strip().upper() if isinstance(code, str) else ""
    if not code or len(code) > 20:
        raise SpecialtyError("Enter a short code for the clinic.")
    name = name.strip() if isinstance(name, str) else ""
    if not name or len(name) > 80:
        raise SpecialtyError("Enter the clinic name.")
    if specialty not in SPECIALTIES:
        raise SpecialtyError("Pick the specialty from the list.")
    routine, urgent = _days(routine_days, "routine"), _days(urgent_days, "urgent")
    if urgent > routine:
        raise SpecialtyError("The urgent target cannot be longer than the routine one.")
    if sc_id is not None and not get_clinic(db, cid, sc_id):
        raise SpecialtyError("That clinic was not found.")
    same = db.execute("SELECT id FROM specialty_clinics WHERE clinic_id = ? AND code = ?", (cid, code)).fetchone()
    if same and same["id"] != sc_id:
        raise SpecialtyError("That code is already used.")
    if sc_id is None:
        sc_id = db.execute("""INSERT INTO specialty_clinics(clinic_id, code, name, specialty, routine_days, urgent_days, active)
                              VALUES (?,?,?,?,?,?,?)""", (cid, code, name, specialty, routine, urgent, 1 if active else 0)).lastrowid
    else:
        db.execute("""UPDATE specialty_clinics SET code = ?, name = ?, specialty = ?, routine_days = ?, urgent_days = ?, active = ?
                      WHERE id = ? AND clinic_id = ?""", (code, name, specialty, routine, urgent, 1 if active else 0, sc_id, cid))
    audit.log(db, cid, user_id, "specialty.clinic.save", "specialty_clinic", sc_id)
    return sc_id


# ------------------------------------------------------------------------------------------------------------------------------ referrals
def get(db, cid, ref_id):
    if not _is_id(ref_id):
        return None
    return db.execute("SELECT * FROM clinic_referrals WHERE id = ? AND clinic_id = ?", (ref_id, cid)).fetchone()


def _load(db, cid, ref_id):
    row = get(db, cid, ref_id)
    if not row:
        raise SpecialtyError("That referral was not found.")
    return row


def refer(db, clinic, user, pid, sc_id, priority, reason, now=None):
    """Send a person to a specialty clinic. Returns the referral's id."""
    cid, now = clinic["id"], _now(clinic, now)
    p = P.get(db, cid, pid) if _is_id(pid) else None
    if not p:
        raise SpecialtyError("That patient was not found.")
    if p["status"] == "archived":
        raise SpecialtyError("This record is archived, so no referral can be added to it.")
    sc = get_clinic(db, cid, sc_id)
    if not sc or not sc["active"]:
        raise SpecialtyError("Pick a clinic from the list.")
    if priority not in PRIORITIES:
        raise SpecialtyError("Pick routine or urgent.")
    reason = " ".join(reason.split()) if isinstance(reason, str) else ""
    if len(reason) < 3:
        raise SpecialtyError("Say why the person is being referred.")
    if len(reason) > MAX_REASON:
        raise SpecialtyError("Keep the reason under 500 characters.")
    if db.execute("SELECT 1 FROM clinic_referrals WHERE clinic_id = ? AND patient_id = ? AND specialty_clinic_id = ? AND status IN ('waiting','accepted','booked')",
                  (cid, pid, sc["id"])).fetchone():
        raise SpecialtyError("This person already has an open referral to that clinic.")
    rid = db.execute("""INSERT INTO clinic_referrals(clinic_id, patient_id, specialty_clinic_id, priority, reason, referred_by, referred_at)
                        VALUES (?,?,?,?,?,?,?)""", (cid, pid, sc["id"], priority, reason, user["id"], to_str(now))).lastrowid
    audit.log(db, cid, user["id"], "specialty.refer", "patient", pid, priority)
    return rid


def accept(db, clinic, user, ref_id, priority=None, now=None):
    """A dentist or manager accepts a referral that is waiting, and may change its priority."""
    cid, now = clinic["id"], _now(clinic, now)
    _decider(user)
    row = _load(db, cid, ref_id)
    if row["status"] != "waiting":
        raise SpecialtyError("Only a referral that is waiting to be looked at can be accepted or declined.")
    priority = priority or row["priority"]
    if priority not in PRIORITIES:
        raise SpecialtyError("Pick routine or urgent.")
    db.execute("""UPDATE clinic_referrals SET status = 'accepted', priority = ?, decided_by = ?, decided_at = ? WHERE id = ? AND clinic_id = ?""",
               (priority, user["id"], to_str(now), row["id"], cid))
    audit.log(db, cid, user["id"], "specialty.accept", "patient", row["patient_id"],
              "priority changed" if priority != row["priority"] else None)


def decline(db, clinic, user, ref_id, why, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _decider(user)
    row = _load(db, cid, ref_id)
    if row["status"] != "waiting":
        raise SpecialtyError("Only a referral that is waiting to be looked at can be accepted or declined.")
    if why not in DECLINE_REASONS:
        raise SpecialtyError("Pick why it is declined, from the list.")
    db.execute("""UPDATE clinic_referrals SET status = 'declined', end_reason = ?, decided_by = ?, decided_at = ? WHERE id = ? AND clinic_id = ?""",
               (why, user["id"], to_str(now), row["id"], cid))
    audit.log(db, cid, user["id"], "specialty.decline", "patient", row["patient_id"], why)


def _visit(db, cid, row):
    return V.get(db, cid, row["visit_id"]) if row["visit_id"] else None


def book(db, clinic, user, ref_id, planned_for, provider_id=None, now=None):
    """Give an accepted referral a date: a planned outpatient visit is made for it. A referral whose visit was cancelled or missed can be
    booked again. Returns the visit's id."""
    cid, now = clinic["id"], _now(clinic, now)
    row = _load(db, cid, ref_id)
    visit = _visit(db, cid, row)
    if not (row["status"] == "accepted" or (row["status"] == "booked" and visit and visit["status"] in ("cancelled", "no_show"))):
        raise SpecialtyError("Only an accepted referral, or one whose visit was cancelled or missed, can be booked.")
    sc = get_clinic(db, cid, row["specialty_clinic_id"])
    try:
        vid = V.plan(db, clinic, user["id"], row["patient_id"], "outpatient", planned_for, reason=sc["name"][:V.MAX_REASON],
                     provider_id=provider_id, now=now)
    except V.VisitError as exc:
        raise SpecialtyError(str(exc))
    db.execute("UPDATE clinic_referrals SET status = 'booked', visit_id = ?, booked_at = ?, bookings = bookings + 1, session_id = NULL, slot_time = NULL WHERE id = ? AND clinic_id = ?",
               (vid, to_str(now), row["id"], cid))
    audit.log(db, cid, user["id"], "specialty.book", "patient", row["patient_id"], "rebooked" if row["status"] == "booked" else None)
    return vid


def record_outcome(db, clinic, user, ref_id, outcome, now=None):
    """The person came and the visit is finished: record what the clinic decided, and close the referral."""
    cid, now = clinic["id"], _now(clinic, now)
    row = _load(db, cid, ref_id)
    if row["status"] != "booked":
        raise SpecialtyError("Only a booked referral can be given an outcome.")
    if outcome not in OUTCOMES:
        raise SpecialtyError("Pick the outcome from the list.")
    visit = _visit(db, cid, row)
    if not visit or visit["status"] != "finished" or visit["disposition"] == "left_early":
        raise SpecialtyError("The person has to have been seen first: finish the clinic visit, then record the outcome.")
    db.execute("""UPDATE clinic_referrals SET status = 'closed', outcome = ?, seen_at = ?, closed_by = ?, closed_at = ? WHERE id = ? AND clinic_id = ?""",
               (outcome, visit["arrived_at"], user["id"], to_str(now), row["id"], cid))
    audit.log(db, cid, user["id"], "specialty.outcome", "patient", row["patient_id"], outcome)


def cancel(db, clinic, user, ref_id, why, now=None):
    """Close an open referral that is no longer needed. A planned visit made for it is cancelled with it."""
    cid, now = clinic["id"], _now(clinic, now)
    row = _load(db, cid, ref_id)
    if row["status"] not in OPEN:
        raise SpecialtyError("That referral is already closed.")
    if why not in CANCEL_REASONS:
        raise SpecialtyError("Pick why it is cancelled, from the list.")
    visit = _visit(db, cid, row)
    if visit and visit["status"] == "in":
        raise SpecialtyError("The person is at the clinic now. Finish the visit and record the outcome instead.")
    if visit and visit["status"] == "finished":
        raise SpecialtyError("The person has been seen. Record the outcome instead.")
    if visit and visit["status"] == "planned":
        V.cancel(db, clinic, user["id"], visit["id"], CANCEL_REASONS[why], now=now)
    db.execute("""UPDATE clinic_referrals SET status = 'cancelled', end_reason = ?, closed_by = ?, closed_at = ? WHERE id = ? AND clinic_id = ?""",
               (why, user["id"], to_str(now), row["id"], cid))
    audit.log(db, cid, user["id"], "specialty.cancel", "patient", row["patient_id"], why)


# ------------------------------------------------------------------------------------------------------------------------------ lists
_SELECT = """SELECT r.*, s.code AS clinic_code, s.name AS clinic_name, s.routine_days, s.urgent_days, p.first_name, p.last_name,
                    v.status AS visit_status, v.planned_for, v.arrived_at AS visit_arrived_at, v.disposition AS visit_disposition,
                    u.display_name AS referred_by_name
             FROM clinic_referrals r JOIN specialty_clinics s ON s.id = r.specialty_clinic_id
             JOIN patients p ON p.id = r.patient_id LEFT JOIN visits v ON v.id = r.visit_id LEFT JOIN users u ON u.id = r.referred_by"""


def target(row):
    return row["urgent_days"] if row["priority"] == "urgent" else row["routine_days"]


def waited(row, now):
    """Calendar days from the referral to the day the person was seen, or to today while they still wait."""
    end = parse_dt(row["seen_at"]).date() if row["seen_at"] else now.date()
    return (end - parse_dt(row["referred_at"]).date()).days


def _dress(row, now):
    d = dict(row)
    d["days"] = waited(row, now)
    d["target"] = target(row)
    d["over"] = row["status"] in OPEN and d["days"] > d["target"]
    d["can_book"] = row["status"] == "accepted" or (row["status"] == "booked" and row["visit_status"] in ("cancelled", "no_show"))
    d["can_close"] = row["status"] == "booked" and row["visit_status"] == "finished" and row["visit_disposition"] != "left_early"
    return d


def waiting_list(db, clinic, sc_id=None, now=None):
    """Open referrals: urgent first, then those waiting longest."""
    cid, now = clinic["id"], _now(clinic, now)
    sql, args = _SELECT + " WHERE r.clinic_id = ? AND r.status IN ('waiting','accepted','booked')", [cid]
    if sc_id is not None:
        sql += " AND r.specialty_clinic_id = ?"
        args.append(sc_id)
    rows = db.execute(sql + " ORDER BY CASE r.priority WHEN 'urgent' THEN 0 ELSE 1 END, r.referred_at, r.id", args).fetchall()
    return [_dress(r, now) for r in rows]


def for_patient(db, clinic, pid, now=None):
    now = _now(clinic, now)
    rows = db.execute(_SELECT + " WHERE r.clinic_id = ? AND r.patient_id = ? ORDER BY r.referred_at DESC, r.id DESC", (clinic["id"], pid)).fetchall()
    return [_dress(r, now) for r in rows]


# ------------------------------------------------------------------------------------------------------------------------------ report
def _day(text):
    try:
        day = parse_date(text) if isinstance(text, str) else None
    except ValueError:
        day = None
    if day is None or day.isoformat() != text:
        raise SpecialtyError("Give both dates as 2026-12-31.")
    return day


def _pct(part, whole):
    return round(part * 100.0 / whole, 1) if whole else None


def report(db, clinic, start, end, now=None):
    """Figures per clinic for referrals made from the first day to the last day, both included, and the list as it stands today."""
    cid, now = clinic["id"], _now(clinic, now)
    first, last = _day(start), _day(end)
    if first > last:
        raise SpecialtyError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise SpecialtyError("Pick a range of one year or less.")
    out = []
    for sc in clinics(db, cid):
        rows = db.execute(_SELECT + " WHERE r.clinic_id = ? AND r.specialty_clinic_id = ? AND substr(r.referred_at, 1, 10) BETWEEN ? AND ?",
                          (cid, sc["id"], start, end)).fetchall()
        seen = [r for r in rows if r["status"] == "closed"]
        days = [waited(r, now) for r in seen]
        in_target = sum(1 for r in seen if waited(r, now) <= target(r))
        open_now = waiting_list(db, clinic, sc["id"], now)
        declined = {k: 0 for k in DECLINE_REASONS}
        for r in rows:
            if r["status"] == "declined":
                declined[r["end_reason"]] += 1
        out.append({"clinic": sc, "referred": len(rows), "urgent": sum(1 for r in rows if r["priority"] == "urgent"), "seen": len(seen),
                    "median_days": statistics.median(days) if days else None,
                    "p90_days": sorted(days)[max(0, math.ceil(0.9 * len(days)) - 1)] if days else None,
                    "in_target_pct": _pct(in_target, len(seen)), "declined": declined, "declined_total": sum(declined.values()),
                    "cancelled": sum(1 for r in rows if r["status"] == "cancelled"),
                    "waiting_now": len(open_now), "over_target_now": sum(1 for r in open_now if r["over"])})
    return {"start": start, "end": end, "clinics": out}


# ------------------------------------------------------------------------------------------------------------------------------ sessions (0.97)
# A session is one sitting of a clinic: a day, a start and end time, and a slot length, for example Tuesday 09:00 to 12:00 in 20-minute
# slots, which gives 9 slots. A manager adds sessions for chosen weekdays over a stretch of up to 92 days (so 92 sessions at most at a time). A referral booked into a session
# takes one slot, and the database refuses a second booked referral in the same slot. A slot whose visit was cancelled or missed is free
# again. Cancelling a session cancels the planned visits in it, and those referrals then show "book again".
SESSION_CANCEL_REASONS = {"clinician_away": "The clinician is away", "room_unavailable": "The room is not available",
                          "public_holiday": "Public holiday", "other": "Another reason"}
WEEKDAYS = {"0": "Monday", "1": "Tuesday", "2": "Wednesday", "3": "Thursday", "4": "Friday", "5": "Saturday", "6": "Sunday"}
MAX_SESSION_DAYS = 92
LIVE_VISIT = ("planned", "in", "finished")


def _hhmm(text, what):
    text = text.strip() if isinstance(text, str) else ""
    if not text.isascii() or len(text) != 5 or text[2] != ":" or not (text[:2] + text[3:]).isdigit() or int(text[:2]) > 23 or int(text[3:]) > 59:
        raise SpecialtyError("Give times as 09:30.")
    return text


def _minutes(hhmm):
    return int(hhmm[:2]) * 60 + int(hhmm[3:])


def slot_times(session):
    """Every slot start of a session, as HH:MM. A slot that would run past the end is not given."""
    start, end, step = _minutes(session["start_time"]), _minutes(session["end_time"]), session["slot_minutes"]
    return [f"{m // 60:02d}:{m % 60:02d}" for m in range(start, end - step + 1, step)]


def add_sessions(db, clinic, user_id, sc_id, first_day, last_day, weekdays, start_time, end_time, slot_minutes, provider_id=None, now=None):
    """Add a session on each chosen weekday from the first day to the last, both included. Returns the ids made. Days that already have a
    session of this clinic at an overlapping time are refused as a whole, so nothing is half done."""
    cid, now = clinic["id"], _now(clinic, now)
    sc = get_clinic(db, cid, sc_id)
    if not sc or not sc["active"]:
        raise SpecialtyError("Pick a clinic from the list.")
    first, last = _day(first_day), _day(last_day)
    if first > last:
        raise SpecialtyError("The first date comes after the last.")
    if first < now.date():
        raise SpecialtyError("Sessions cannot start on a day that has already gone.")
    if (last - first).days + 1 > MAX_SESSION_DAYS:
        raise SpecialtyError("Add sessions for up to 92 days at a time.")
    days = sorted(set(weekdays or []))
    if not days or any(w not in WEEKDAYS for w in days):
        raise SpecialtyError("Pick at least one weekday.")
    start, end = _hhmm(start_time, "start"), _hhmm(end_time, "end")
    try:
        step = int(str(slot_minutes).strip())
    except (TypeError, ValueError):
        step = 0
    if not 5 <= step <= 240:
        raise SpecialtyError("A slot is from 5 to 240 minutes.")
    if _minutes(end) - _minutes(start) < step:
        raise SpecialtyError("The session must be long enough for at least one slot.")
    if provider_id and not db.execute("SELECT 1 FROM providers WHERE id = ? AND clinic_id = ? AND active = 1", (provider_id, cid)).fetchone():
        raise SpecialtyError("That clinician was not found in this clinic.")
    want = []
    day = first
    while day <= last:
        if str(day.weekday()) in days:
            want.append(day.isoformat())
        day += timedelta(days=1)
    if not want:
        raise SpecialtyError("None of those weekdays falls between the two dates.")
    for d in want:
        if db.execute("""SELECT 1 FROM specialty_sessions WHERE specialty_clinic_id = ? AND day = ? AND status = 'open'
                         AND start_time < ? AND end_time > ?""", (sc["id"], d, end, start)).fetchone():
            raise SpecialtyError("The clinic already has a session at that time on one of those days. Nothing was added.")
    ids = [db.execute("""INSERT INTO specialty_sessions(clinic_id, specialty_clinic_id, day, start_time, end_time, slot_minutes, provider_id, created_by)
                         VALUES (?,?,?,?,?,?,?,?)""", (cid, sc["id"], d, start, end, step, provider_id or None, user_id)).lastrowid for d in want]
    audit.log(db, cid, user_id, "specialty.sessions.add", "specialty_clinic", sc["id"], f"{len(ids)} sessions")
    return ids


def get_session(db, cid, session_id):
    if not _is_id(session_id):
        return None
    return db.execute("SELECT * FROM specialty_sessions WHERE id = ? AND clinic_id = ?", (session_id, cid)).fetchone()


def _holders(db, session_id):
    """The referrals booked into a session whose visit still counts (planned, here or finished), by slot."""
    rows = db.execute("""SELECT r.*, v.status AS visit_status, p.first_name, p.last_name FROM clinic_referrals r
                         JOIN visits v ON v.id = r.visit_id JOIN patients p ON p.id = r.patient_id
                         WHERE r.session_id = ? AND r.status IN ('booked','closed')""", (session_id,)).fetchall()
    return {r["slot_time"]: r for r in rows if r["visit_status"] in LIVE_VISIT}


def sessions(db, clinic, sc_id=None, first_day=None, days=28, now=None):
    """Sessions from a day (today by default) for a number of days, each with its slots and who holds each slot."""
    cid, now = clinic["id"], _now(clinic, now)
    start = first_day or now.date().isoformat()
    end = (parse_date(start) + timedelta(days=days - 1)).isoformat()
    sql = """SELECT s.*, c.name AS clinic_name, pr.name AS provider_name FROM specialty_sessions s
             JOIN specialty_clinics c ON c.id = s.specialty_clinic_id LEFT JOIN providers pr ON pr.id = s.provider_id
             WHERE s.clinic_id = ? AND s.day BETWEEN ? AND ?"""
    args = [cid, start, end]
    if sc_id is not None:
        sql += " AND s.specialty_clinic_id = ?"
        args.append(sc_id)
    out = []
    for s in db.execute(sql + " ORDER BY s.day, s.start_time, c.name", args).fetchall():
        held = _holders(db, s["id"])
        slots = [{"time": t, "holder": held.get(t)} for t in slot_times(s)]
        out.append(dict(s, slots=slots, capacity=len(slots), booked=sum(1 for x in slots if x["holder"])))
    return out


def free_slots(db, clinic, sc_id, now=None, days=60, limit=60):
    """Free slots of one clinic's open sessions, soonest first, from now: (session id, day, HH:MM, clinician name)."""
    now = _now(clinic, now)
    out = []
    for s in sessions(db, clinic, sc_id, now.date().isoformat(), days, now):
        if s["status"] != "open":
            continue
        for slot in s["slots"]:
            if slot["holder"] is None and f"{s['day']} {slot['time']}" > to_str(now):
                out.append({"session_id": s["id"], "day": s["day"], "time": slot["time"], "provider_name": s["provider_name"]})
                if len(out) >= limit:
                    return out
    return out


def book_slot(db, clinic, user, ref_id, session_id, slot_time, now=None):
    """Book a referral into one slot of a session of its own clinic. Returns the visit's id."""
    cid, now = clinic["id"], _now(clinic, now)
    row = _load(db, cid, ref_id)
    s = get_session(db, cid, session_id)
    if not s or s["specialty_clinic_id"] != row["specialty_clinic_id"]:
        raise SpecialtyError("Pick a session of the clinic the person is referred to.")
    if s["status"] != "open":
        raise SpecialtyError("That session is cancelled. Pick another slot.")
    if slot_time not in slot_times(s):
        raise SpecialtyError("Pick one of the session's slots.")
    if f"{s['day']} {slot_time}" <= to_str(now):
        raise SpecialtyError("That slot has already gone. Pick a later one.")
    held = _holders(db, s["id"]).get(slot_time)
    if held:
        raise SpecialtyError("That slot is already taken. Pick another.")
    # A referral still marked in this slot whose visit was cancelled or missed gives the slot up.
    db.execute("""UPDATE clinic_referrals SET session_id = NULL, slot_time = NULL WHERE session_id = ? AND slot_time = ? AND id != ?""",
               (s["id"], slot_time, row["id"]))
    vid = book(db, clinic, user, ref_id, f"{s['day']} {slot_time}", s["provider_id"], now=now)
    db.execute("UPDATE clinic_referrals SET session_id = ?, slot_time = ? WHERE id = ? AND clinic_id = ?", (s["id"], slot_time, row["id"], cid))
    return vid


def cancel_session(db, clinic, user, session_id, why, now=None):
    """Cancel a session. Its planned visits are cancelled, so their referrals show "book again". A session with someone already seen or
    at the clinic in it cannot be cancelled."""
    cid, now = clinic["id"], _now(clinic, now)
    if user["role"] != "manager":
        raise SpecialtyError("Only a manager can cancel a clinic session.")
    s = get_session(db, cid, session_id)
    if not s:
        raise SpecialtyError("That session was not found.")
    if s["status"] != "open":
        raise SpecialtyError("That session is already cancelled.")
    if why not in SESSION_CANCEL_REASONS:
        raise SpecialtyError("Pick why the session is cancelled, from the list.")
    held = _holders(db, s["id"])
    if any(r["visit_status"] in ("in", "finished") for r in held.values()):
        raise SpecialtyError("Someone in this session has already come. Cancel the remaining people one by one instead.")
    for r in held.values():
        V.cancel(db, clinic, user["id"], r["visit_id"], "Clinic session cancelled: " + SESSION_CANCEL_REASONS[why], now=now)
        db.execute("UPDATE clinic_referrals SET session_id = NULL, slot_time = NULL WHERE id = ?", (r["id"],))
    db.execute("UPDATE specialty_sessions SET status = 'cancelled', cancel_reason = ? WHERE id = ? AND clinic_id = ?", (why, s["id"], cid))
    audit.log(db, cid, user["id"], "specialty.session.cancel", "specialty_clinic", s["specialty_clinic_id"], f"{why}, {len(held)} visits cancelled")
    return len(held)


# ------------------------------------------------------------------------------------------------------------------------------ letters (0.98)
# Two letters go with a referral, both kept in the person's letters (services/letters.py) with the words as printed:
#   referral  to the clinic, from the referrer: who the person is, the priority and the reason. Written any time before it is closed.
#   outcome   back to the referrer once the person was seen: when, the outcome, and the clinic's findings and advice.
# The wording starts from a draft filled from the record; the clinician can change any word before saving. Each letter is written once
# per referral; the saved letter can be printed again from the person's letters.
LETTER_KINDS = {"referral": "Referral letter", "outcome": "Letter back to the referrer"}


def _person_line(p):
    dob = f", born {p['dob']}" if p["dob"] else ""
    return f"{p['first_name']} {p['last_name']}{dob}"


def draft_letter(db, clinic, ref_id, kind):
    """The title, addressee and starting words of a letter for a referral. Refuses a letter that does not fit the referral's state."""
    cid = clinic["id"]
    row = _load(db, cid, ref_id)
    if kind not in LETTER_KINDS:
        raise SpecialtyError("Pick which letter to write.")
    p = P.get(db, cid, row["patient_id"])
    sc = get_clinic(db, cid, row["specialty_clinic_id"])
    by = db.execute("SELECT display_name FROM users WHERE id = ?", (row["referred_by"],)).fetchone() if row["referred_by"] else None
    referrer = by["display_name"] if by else ""
    if kind == "referral":
        if row["status"] in ("declined", "cancelled"):
            raise SpecialtyError("A declined or cancelled referral needs no referral letter.")
        if row["referral_letter_id"]:
            raise SpecialtyError("The referral letter is already written. Print it from the person's letters.")
        body = (f"Dear colleague\n\nPlease see {_person_line(p)}, referred to the {sc['name']} on {row['referred_at'][:10]} "
                f"as {PRIORITIES[row['priority']].lower()}.\n\nReason for the referral: {row['reason']}\n\n"
                f"Relevant history and findings: \n\nYours sincerely\n\n{referrer}")
        return {"title": f"Referral to {sc['name']}", "addressee": sc["name"], "body": body}
    if row["status"] != "closed":
        raise SpecialtyError("The letter back is written once the person has been seen and the outcome recorded.")
    if row["outcome_letter_id"]:
        raise SpecialtyError("The letter back is already written. Print it from the person's letters.")
    body = (f"Dear {referrer or 'colleague'}\n\nThank you for referring {_person_line(p)}, who was seen in the {sc['name']} on "
            f"{row['seen_at'][:10]}.\n\nOutcome: {OUTCOMES[row['outcome']]}.\n\nFindings and advice: \n\nYours sincerely\n\n")
    return {"title": f"{sc['name']}: outcome", "addressee": referrer, "body": body}


def save_letter(db, clinic, user, ref_id, kind, body, provider_id=None):
    """Save the letter with the words as written, link it to the referral, and return the letter's id."""
    from . import letters as L
    cid = clinic["id"]
    if user["role"] not in ("dentist", "manager", "assistant"):
        raise SpecialtyError("Only clinical staff can write these letters.")
    d = draft_letter(db, clinic, ref_id, kind)
    row = _load(db, cid, ref_id)
    body = body.strip() if isinstance(body, str) else ""
    if len(body) < 20:
        raise SpecialtyError("Write the letter before saving it.")
    try:
        lid = L.save_letter(db, clinic, user["id"], row["patient_id"], d["title"], body, d["addressee"], provider_id=provider_id)
    except L.LetterError as exc:
        raise SpecialtyError(str(exc))
    column = "referral_letter_id" if kind == "referral" else "outcome_letter_id"
    db.execute(f"UPDATE clinic_referrals SET {column} = ? WHERE id = ? AND clinic_id = ?", (lid, row["id"], cid))
    audit.log(db, cid, user["id"], "specialty.letter", "patient", row["patient_id"], kind)
    return lid
