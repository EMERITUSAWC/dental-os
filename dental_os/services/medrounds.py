"""Ward medicine rounds (version 0.106). A medicine from an issued prescription is put on the ward round for a person who is here in a bed visit (an
inpatient, a day case or an emergency), with the times of day it is due (up to six). Only a dentist or a manager may put a medicine on the round or
take it off. Each due dose is then recorded by clinical staff as:

  given     with the time it was given; a controlled medicine needs a second member of the clinical staff as a witness
  held      not given on purpose, with a reason from a fixed list (for example nil by mouth)
  refused   the person said no, with a reason
  missed    not given for another reason (for example the medicine was not available), with a reason

A dose can be given up to an hour before it is due, and is overdue an hour after. A wrong entry is struck out with a coded reason and kept, and the dose
can then be recorded again. The round ends when it is stopped, when the prescription is cancelled, or when the visit ends.

The round list shows every dose due on the wards from a day ago to the end of today, with what is due now and what is overdue. This is a record and a
prompt: whether to give a medicine is the clinician's decision. Nothing typed is stored, and audit entries say what happened, never the medicine.

From version 0.108 a medicine can also be given as needed (PRN): it has no set times, but the most doses in any 24 hours and the least time between
two doses. Each dose given records why (pain, feeling sick and so on). A dose too soon after another, or one more than the 24-hour limit, is refused.
Set times can be typed or made from "every 4, 6, 8, 12 or 24 hours from" a first time."""
import re
from datetime import datetime, timedelta

from . import audit, patients as P, permissions, wards as W
from .timeutil import now_local, parse_dt, to_str

OUTCOMES = {"given": "Given", "held": "Held", "refused": "Refused", "missed": "Missed"}
NOT_GIVEN_REASONS = {"nil_by_mouth": "Nil by mouth", "asleep": "Asleep", "away": "Away from the ward", "unwell": "Too unwell or being sick",
                     "not_available": "Medicine not available", "clinical_hold": "Held on clinical advice", "declined": "The person declined",
                     "other": "Other"}
STOP_REASONS = {"course_done": "Course finished", "changed": "Dose or medicine changed", "doctor_stopped": "Stopped by the prescriber",
                "reaction": "Reaction or side effect", "entered_wrongly": "Entered wrongly"}
AUTO_STOPS = {"visit_ended": "The visit ended", "rx_cancelled": "The prescription was cancelled"}       # set by the system, never picked
ALL_STOPS = {**STOP_REASONS, **AUTO_STOPS}
STRIKE_REASONS = {"wrong_person": "Wrong person", "wrong_value": "Wrong value", "duplicate": "Duplicate", "other": "Other"}
STATES = {"due": "Due now", "overdue": "Overdue", "later": "Later", **OUTCOMES}
SCHEDULES = {"times": "At set times", "prn": "As needed"}                                                  # 0.108
PRN_REASONS = {"pain": "Pain", "nausea": "Feeling sick", "fever": "Fever", "agitation": "Agitation", "breathlessness": "Breathlessness",
               "sleep": "To help sleep", "other": "Other"}
EVERY_HOURS = (4, 6, 8, 12, 24)             # "every so many hours" is turned into times of day
MAX_PER_DAY, MIN_GAP = (1, 24), (15, 1440)
BED_TYPES = ("inpatient", "day_case", "emergency")
MAX_TIMES = 6
EARLY_MINUTES = 60          # a dose can be given this long before it is due
LATE_MINUTES = 60           # and is overdue this long after
LOOK_BACK_HOURS = 24        # the round shows doses from this long ago
MAX_AHEAD_HOURS = 24        # a round can start at most this far ahead
LIST_LIMIT = 200

TIME_HELP = "Give the time as 2026-12-31 14:30."
TIMES_HELP = "Give the times as 08:00, up to six a day, each once."
NOT_HERE = "The person must be here, as an inpatient, a day case or an emergency."
NOT_FOUND = "That round was not found."
OFF = "That medicine is no longer on the round."
NOT_THEIRS = "That medicine is not on one of this person's prescriptions."


class RoundError(Exception):
    pass


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def parse_times(value):
    """'20:00, 08:00 14:00' (or a list) as ['08:00', '14:00', '20:00']. Two-digit hours and minutes only, one to six times, each once."""
    if isinstance(value, (list, tuple)):
        parts = list(value)
    elif isinstance(value, str):
        parts = [p for p in re.split(r"[,\s]+", value.strip()) if p]
    else:
        raise RoundError(TIMES_HELP)
    if not 1 <= len(parts) <= MAX_TIMES:
        raise RoundError(TIMES_HELP)
    for p in parts:
        if not (isinstance(p, str) and re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", p)):
            raise RoundError(TIMES_HELP)
    if len(set(parts)) != len(parts):
        raise RoundError(TIMES_HELP)
    return sorted(parts)


def _time(text):
    if not isinstance(text, str):
        raise RoundError(TIME_HELP)
    text = text.strip().replace("T", " ")
    try:
        when = parse_dt(text)
    except ValueError:
        raise RoundError(TIME_HELP)
    if to_str(when) != text:
        raise RoundError(TIME_HELP)
    return when


def _person(db, clinic, pid):
    person = P.get(db, clinic["id"], pid) if _int(pid) else None
    if not person:
        raise RoundError("That person was not found.")
    if person["anonymised_on"]:
        raise RoundError("That person has been anonymised.")
    return person


def _here(db, cid, pid):
    """The bed visit that is going on, the latest if there are several, or None."""
    marks = ",".join("?" for _ in BED_TYPES)
    return db.execute(f"""SELECT * FROM visits WHERE clinic_id = ? AND patient_id = ? AND status = 'in' AND visit_type IN ({marks})
                          ORDER BY arrived_at DESC, id DESC LIMIT 1""", (cid, pid, *BED_TYPES)).fetchone()


def _order(db, cid, oid):
    row = db.execute("""SELECT o.*, i.controlled, i.name, r.status AS rx_status FROM ward_med_orders o
                        JOIN prescription_items i ON i.id = o.prescription_item_id AND i.clinic_id = o.clinic_id
                        JOIN prescriptions r ON r.id = i.prescription_id AND r.clinic_id = o.clinic_id
                        WHERE o.id = ? AND o.clinic_id = ?""", (oid, cid)).fetchone() if _int(oid) else None
    if not row:
        raise RoundError(NOT_FOUND)
    return row


# ----------------------------------------------------------------------------------------------------------------------------- starting and stopping
def times_every(first, hours):
    """Times of day for a dose every `hours` hours from `first` (08:00 every 6 hours is 02:00 08:00 14:00 20:00)."""
    if not _int(hours) or hours not in EVERY_HOURS:
        raise RoundError("Pick every 4, 6, 8, 12 or 24 hours.")
    start_at = parse_times(first)
    if len(start_at) != 1:
        raise RoundError(TIMES_HELP)
    h, m = (int(x) for x in start_at[0].split(":"))
    return sorted(f"{(h + k * hours) % 24:02d}:{m:02d}" for k in range(24 // hours))


def _whole(value, low, high, message):
    if not _int(value) or not low <= value <= high:
        raise RoundError(message)
    return value


def start(db, clinic, user, pid, item_id, times, at=None, now=None, schedule="times", max_per_day=None, min_gap_minutes=None):
    """Put a prescribed medicine on the round. Returns the round's id. A medicine given as needed (schedule 'prn') has no times, but the most doses
    in any 24 hours and the least time between two doses."""
    cid, now = clinic["id"], _now(clinic, now)
    if not permissions.can_sign(user):
        raise RoundError("Only a dentist or a manager can put a medicine on the ward round.")
    _person(db, clinic, pid)
    visit = _here(db, cid, pid)
    if not visit:
        raise RoundError(NOT_HERE)
    item = db.execute("""SELECT i.*, r.status AS rx_status FROM prescription_items i JOIN prescriptions r ON r.id = i.prescription_id AND r.clinic_id = i.clinic_id
                         WHERE i.id = ? AND i.clinic_id = ? AND r.patient_id = ?""", (item_id, cid, pid)).fetchone() if _int(item_id) else None
    if not item:
        raise RoundError(NOT_THEIRS)
    if item["rx_status"] != "issued":
        raise RoundError("That prescription was cancelled.")
    if db.execute("SELECT 1 FROM ward_med_orders WHERE clinic_id = ? AND prescription_item_id = ? AND status = 'active'", (cid, item_id)).fetchone():
        raise RoundError("That medicine is already on the round.")
    if schedule == "prn":
        if times not in (None, "", []):
            raise RoundError("A medicine given as needed has no set times.")
        times = []
        max_per_day = _whole(max_per_day, *MAX_PER_DAY, "Give the most doses in 24 hours as a whole number from 1 to 24.")
        min_gap_minutes = _whole(min_gap_minutes, *MIN_GAP, "Give the least time between doses, from 15 minutes to 24 hours.")
    elif schedule == "times":
        if max_per_day is not None or min_gap_minutes is not None:
            raise RoundError("A limit per day and a gap belong to a medicine given as needed.")
        times = parse_times(times)
    else:
        raise RoundError("Pick set times or as needed.")
    when = now if at in (None, "") else _time(at)
    if when < parse_dt(visit["arrived_at"]):
        raise RoundError("The round cannot start before the person arrived.")
    if when > now + timedelta(hours=MAX_AHEAD_HOURS):
        raise RoundError("The round can start at most a day ahead.")
    oid = db.execute("""INSERT INTO ward_med_orders(clinic_id, patient_id, visit_id, prescription_item_id, schedule, times, max_per_day, min_gap_minutes,
                        starts_at, started_by) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                     (cid, pid, visit["id"], item_id, schedule, " ".join(times), max_per_day, min_gap_minutes, to_str(when), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "wardmed.start", "ward_med_order", oid, "as needed" if schedule == "prn" else f"{len(times)} a day")
    return oid


def stop(db, clinic, user, oid, reason, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    row = _order(db, cid, oid)
    if not permissions.can_sign(user):
        raise RoundError("Only a dentist or a manager can take a medicine off the ward round.")
    if row["status"] != "active":
        raise RoundError(OFF)
    if not isinstance(reason, str) or reason not in STOP_REASONS:
        raise RoundError("Pick why it is stopped, from the list.")
    stopped = max(to_str(now), row["starts_at"])
    n = db.execute("""UPDATE ward_med_orders SET status = 'stopped', stopped_at = ?, stopped_by = ?, stop_reason = ?
                      WHERE id = ? AND clinic_id = ? AND status = 'active'""", (stopped, user["id"], reason, oid, cid)).rowcount
    if n != 1:
        raise RoundError("That has just changed. Look at it again.")
    audit.log(db, cid, user["id"], "wardmed.stop", "ward_med_order", oid, reason)


def _auto_stop(db, where, args, reason, at):
    db.execute(f"""UPDATE ward_med_orders SET status = 'stopped', stop_reason = ?, stopped_at = CASE WHEN starts_at > ? THEN starts_at ELSE ? END
                   WHERE status = 'active' AND {where}""", (reason, at, at, *args))


def end_visit(db, cid, visit_id, ended_at):
    """The visit has ended: its rounds end with it, at the time the person left (never before a round started)."""
    _auto_stop(db, "clinic_id = ? AND visit_id = ?", (cid, visit_id), "visit_ended", ended_at)


def end_prescription(db, clinic, rx_id):
    """The prescription was cancelled: its medicines come off the round now."""
    cid = clinic["id"]
    _auto_stop(db, "clinic_id = ? AND prescription_item_id IN (SELECT id FROM prescription_items WHERE clinic_id = ? AND prescription_id = ?)",
               (cid, cid, rx_id), "rx_cancelled", to_str(_now(clinic, None)))


# ----------------------------------------------------------------------------------------------------------------------------- doses
def _is_slot(order, due):
    return due.strftime("%H:%M") in order["times"].split() and due >= parse_dt(order["starts_at"])


def record(db, clinic, user, oid, due_at, outcome, reason=None, at=None, witness_id=None, now=None):
    """Record what happened to one due dose. Returns its id. Nothing is stored when it is refused."""
    cid, now = clinic["id"], _now(clinic, now)
    order = _order(db, cid, oid)
    if not permissions.can_clinical(user):
        raise RoundError("Only clinical staff can record a dose.")
    if order["status"] != "active":
        raise RoundError(OFF)
    if order["schedule"] == "prn":
        raise RoundError("This medicine is given as needed. Record it with Give a dose.")
    try:
        due = parse_dt(due_at) if isinstance(due_at, str) else None
    except ValueError:
        due = None
    if due is None or to_str(due) != due_at or not _is_slot(order, due):
        raise RoundError("That is not one of the times this medicine is due.")
    if due > now + timedelta(minutes=EARLY_MINUTES):
        raise RoundError("That dose is not due yet. A dose can be given up to an hour early.")
    if not isinstance(outcome, str) or outcome not in OUTCOMES:
        raise RoundError("Pick what happened to the dose, from the list.")
    reason = reason or ""
    if outcome == "given":
        if reason:
            raise RoundError("A dose that was given needs no reason.")
    elif not isinstance(reason, str) or reason not in NOT_GIVEN_REASONS:
        raise RoundError("Pick why the dose was not given, from the list.")
    when = now if at in (None, "") else _time(at)
    if when > now:
        raise RoundError("The time cannot be in the future.")
    if when < due - timedelta(minutes=EARLY_MINUTES):
        raise RoundError("The time cannot be more than an hour before the dose was due.")
    witness = _witness(db, cid, user, order, outcome, witness_id)
    if db.execute("SELECT 1 FROM ward_med_doses WHERE clinic_id = ? AND order_id = ? AND due_at = ? AND void_reason = ''",
                  (cid, oid, to_str(due))).fetchone():
        raise RoundError("That dose is already recorded. Strike it out first if it is wrong.")
    did = db.execute("""INSERT INTO ward_med_doses(clinic_id, patient_id, order_id, visit_id, due_at, outcome, reason, given_at, recorded_by, witness_by)
                        VALUES (?,?,?,?,?,?,?,?,?,?)""", (cid, order["patient_id"], oid, order["visit_id"], to_str(due), outcome, reason, to_str(when),
                                                         user["id"], witness)).lastrowid
    audit.log(db, cid, user["id"], "wardmed.dose", "ward_med_dose", did, outcome)
    return did


def _witness(db, cid, user, order, outcome, witness_id):
    """The witness's id, or None. A controlled medicine given needs one; a witness goes only with a dose given."""
    if witness_id not in (None, ""):
        if outcome != "given":
            raise RoundError("A witness is only recorded for a dose that was given.")
        row = db.execute("SELECT * FROM users WHERE id = ? AND clinic_id = ? AND active = 1", (witness_id, cid)).fetchone() if _int(witness_id) else None
        if not row or row["id"] == user["id"] or not permissions.can_clinical(row):
            raise RoundError("The witness must be someone else on the clinical staff.")
        return row["id"]
    if outcome == "given" and order["controlled"]:
        raise RoundError("A controlled medicine needs a second member of the clinical staff to witness it.")
    return None


def _given_times(db, cid, oid):
    return [parse_dt(r[0]) for r in db.execute("""SELECT given_at FROM ward_med_doses WHERE clinic_id = ? AND order_id = ? AND outcome = 'given'
                                                  AND void_reason = '' ORDER BY given_at""", (cid, oid)).fetchall()]


def give_prn(db, clinic, user, oid, prn_reason, at=None, witness_id=None, now=None):
    """Record a dose of a medicine given as needed, with why it was given. Refused when it is too soon after another dose (either side of it)
    or when it would make more doses than allowed in any 24 hours. Returns its id."""
    cid, now = clinic["id"], _now(clinic, now)
    order = _order(db, cid, oid)
    if not permissions.can_clinical(user):
        raise RoundError("Only clinical staff can record a dose.")
    if order["status"] != "active":
        raise RoundError(OFF)
    if order["schedule"] != "prn":
        raise RoundError("This medicine has set times. Record the dose against its time.")
    if not isinstance(prn_reason, str) or prn_reason not in PRN_REASONS:
        raise RoundError("Pick why the dose is given, from the list.")
    when = now if at in (None, "") else _time(at)
    if when > now:
        raise RoundError("The time cannot be in the future.")
    if when < parse_dt(order["starts_at"]):
        raise RoundError("The time cannot be before the medicine was put on the round.")
    given = _given_times(db, cid, oid)
    gap = timedelta(minutes=order["min_gap_minutes"])
    if any(abs(when - t) < gap for t in given):
        raise RoundError("That is too soon after another dose of this medicine.")
    every = sorted(given + [when])
    day = timedelta(hours=24)
    if any(sum(1 for t in every if end - day < t <= end) > order["max_per_day"] for end in every):
        raise RoundError("That would be more doses in 24 hours than allowed.")
    witness = _witness(db, cid, user, order, "given", witness_id)
    stamp = to_str(when)
    if db.execute("SELECT 1 FROM ward_med_doses WHERE clinic_id = ? AND order_id = ? AND due_at = ? AND void_reason = ''", (cid, oid, stamp)).fetchone():
        raise RoundError("That dose is already recorded. Strike it out first if it is wrong.")
    did = db.execute("""INSERT INTO ward_med_doses(clinic_id, patient_id, order_id, visit_id, due_at, outcome, reason, given_at, prn_reason, recorded_by,
                        witness_by) VALUES (?,?,?,?,?,'given','',?,?,?,?)""",
                     (cid, order["patient_id"], oid, order["visit_id"], stamp, stamp, prn_reason, user["id"], witness)).lastrowid
    audit.log(db, cid, user["id"], "wardmed.prn", "ward_med_dose", did, prn_reason)
    return did


def prn_state(db, cid, order, now):
    """For a medicine given as needed: how many doses in the last 24 hours, the last one, and from when the next may be given."""
    given = [t for t in _given_times(db, cid, order["id"]) if t <= now]
    recent = [t for t in given if t > now - timedelta(hours=24)]
    nxt = given[-1] + timedelta(minutes=order["min_gap_minutes"]) if given else None
    if len(recent) >= order["max_per_day"]:
        full = recent[len(recent) - order["max_per_day"]] + timedelta(hours=24)
        nxt = max(nxt, full) if nxt else full
    allowed = nxt is None or nxt <= now
    return {"given_24h": len(recent), "max_per_day": order["max_per_day"], "last_given": to_str(given[-1]) if given else None,
            "next_from": to_str(nxt) if nxt and not allowed else None, "allowed": allowed}


def strike(db, clinic, user, did, reason, now=None):
    """Strike a dose out. Only the person who recorded it, a dentist or a manager may. The row is kept."""
    cid, now = clinic["id"], _now(clinic, now)
    row = db.execute("SELECT * FROM ward_med_doses WHERE id = ? AND clinic_id = ?", (did, cid)).fetchone() if _int(did) else None
    if not row:
        raise RoundError("That dose was not found.")
    if row["void_reason"]:
        raise RoundError("That dose is already struck out.")
    if row["recorded_by"] != user["id"] and not permissions.can_sign(user):
        raise RoundError("Only the person who recorded it, a dentist or a manager can strike it out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise RoundError("Pick why it is struck out, from the list.")
    n = db.execute("""UPDATE ward_med_doses SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ? AND void_reason = ''""",
                   (reason, to_str(now), user["id"], did, cid)).rowcount
    if n != 1:
        raise RoundError("That has just changed. Look at it again.")
    audit.log(db, cid, user["id"], "wardmed.strike", "ward_med_dose", did, reason)


# ----------------------------------------------------------------------------------------------------------------------------- what to show
def _slots(order, doses, now):
    """The round's doses from a day ago to the end of today, each with its state. A recorded dose always shows."""
    first = max(now - timedelta(hours=LOOK_BACK_HOURS), parse_dt(order["starts_at"]))
    last = datetime.combine(now.date() + timedelta(days=1), datetime.min.time())
    stop_at = parse_dt(order["stopped_at"]) if order["stopped_at"] else None
    out, day = [], first.date()
    while day <= now.date():
        for t in order["times"].split():
            due = datetime.combine(day, datetime.strptime(t, "%H:%M").time())
            key = to_str(due)
            dose = doses.get(key)
            if not (first <= due < last) and not dose:
                continue
            if stop_at and due >= stop_at and not dose:
                continue
            if dose:
                state = dose["outcome"]
            elif due > now + timedelta(minutes=EARLY_MINUTES):
                state = "later"
            elif now > due + timedelta(minutes=LATE_MINUTES):
                state = "overdue"
            else:
                state = "due"
            out.append({"due_at": key, "state": state, "dose": dose})
        day += timedelta(days=1)
    return out


def _live_doses(db, cid, oid):
    return {r["due_at"]: dict(r) for r in db.execute("SELECT * FROM ward_med_doses WHERE clinic_id = ? AND order_id = ? AND void_reason = ''",
                                                     (cid, oid)).fetchall()}


ORDER_COLS = """o.*, i.name, i.strength, i.form, i.dose, i.controlled, su.display_name AS started_name"""


def chart(db, clinic, pid, now=None):
    """One person's ward medicines: the bed visit going on (if any), each round with its doses from a day ago to the end of today, every dose
    recorded (struck ones too), and the prescribed medicines that can still be put on the round."""
    cid, now = clinic["id"], _now(clinic, now)
    visit = _here(db, cid, pid)
    orders = []
    for r in db.execute(f"""SELECT {ORDER_COLS} FROM ward_med_orders o JOIN prescription_items i ON i.id = o.prescription_item_id AND i.clinic_id = o.clinic_id
                            LEFT JOIN users su ON su.id = o.started_by WHERE o.clinic_id = ? AND o.patient_id = ?
                            ORDER BY CASE o.status WHEN 'active' THEN 0 ELSE 1 END, o.starts_at DESC, o.id DESC LIMIT ?""", (cid, pid, LIST_LIMIT)).fetchall():
        o = dict(r)
        o["times"] = o["times"].split()
        o["slots"] = _slots(r, _live_doses(db, cid, r["id"]), now) if r["status"] == "active" and r["schedule"] == "times" else []
        o["prn"] = prn_state(db, cid, r, now) if r["schedule"] == "prn" else None
        orders.append(o)
    doses = [dict(d, struck=bool(d["void_reason"])) for d in db.execute(
        """SELECT d.*, i.name, i.strength, ru.display_name AS recorded_name, wu.display_name AS witness_name FROM ward_med_doses d
           JOIN ward_med_orders o ON o.id = d.order_id AND o.clinic_id = d.clinic_id JOIN prescription_items i ON i.id = o.prescription_item_id
           LEFT JOIN users ru ON ru.id = d.recorded_by LEFT JOIN users wu ON wu.id = d.witness_by
           WHERE d.clinic_id = ? AND d.patient_id = ? ORDER BY d.due_at DESC, d.id DESC LIMIT ?""", (cid, pid, LIST_LIMIT)).fetchall()]
    can_start = []
    if visit:
        can_start = [dict(r) for r in db.execute(
            """SELECT i.id, i.name, i.strength, i.form, i.dose, i.controlled, r.issued_on FROM prescription_items i
               JOIN prescriptions r ON r.id = i.prescription_id AND r.clinic_id = i.clinic_id
               WHERE i.clinic_id = ? AND r.patient_id = ? AND r.status = 'issued'
                 AND NOT EXISTS (SELECT 1 FROM ward_med_orders o WHERE o.prescription_item_id = i.id AND o.status = 'active')
               ORDER BY r.issued_on DESC, i.id LIMIT ?""", (cid, pid, LIST_LIMIT)).fetchall()]
    witnesses = [dict(u) for u in db.execute("""SELECT id, display_name FROM users WHERE clinic_id = ? AND active = 1 AND role IN ('manager','dentist','assistant')
                                                ORDER BY lower(display_name), id""", (cid,)).fetchall()]
    return {"here": dict(visit) if visit else None, "orders": orders, "doses": doses, "can_start": can_start, "witnesses": witnesses, "now": to_str(now)}


def round_list(db, clinic, ward_id=None, now=None):
    """Every dose on the round for people in a bed (the whole clinic or one ward), from a day ago to the end of today, in time order, with counts."""
    cid, now = clinic["id"], _now(clinic, now)
    ward = None
    if ward_id is not None:
        ward = W.get_ward(db, cid, ward_id) if _int(ward_id) else None
        if not ward:
            raise RoundError("That ward was not found.")
    marks = ",".join("?" for _ in BED_TYPES)
    sql = f"""SELECT {ORDER_COLS}, p.first_name, p.last_name, b.label AS bed, w.name AS ward, w.id AS ward_id
              FROM ward_med_orders o JOIN prescription_items i ON i.id = o.prescription_item_id AND i.clinic_id = o.clinic_id
              JOIN visits v ON v.id = o.visit_id AND v.clinic_id = o.clinic_id JOIN patients p ON p.id = o.patient_id AND p.clinic_id = o.clinic_id
              LEFT JOIN users su ON su.id = o.started_by
              LEFT JOIN bed_stays s ON s.visit_id = v.id AND s.clinic_id = v.clinic_id AND s.ended_at IS NULL
              LEFT JOIN beds b ON b.id = s.bed_id AND b.clinic_id = v.clinic_id LEFT JOIN wards w ON w.id = b.ward_id AND w.clinic_id = v.clinic_id
              WHERE o.clinic_id = ? AND o.status = 'active' AND v.status = 'in' AND v.visit_type IN ({marks})"""
    args = [cid, *BED_TYPES]
    if ward:
        sql += " AND w.id = ?"
        args.append(ward["id"])
    rows, prn = [], []
    for r in db.execute(sql + " ORDER BY o.id", args).fetchall():
        if r["schedule"] == "prn":
            prn.append({"order_id": r["id"], "patient_id": r["patient_id"], "name": f"{r['first_name']} {r['last_name']}", "ward": r["ward"] or "",
                        "bed": r["bed"] or "", "medicine": r["name"], "strength": r["strength"], "dose": r["dose"], "controlled": r["controlled"],
                        **prn_state(db, cid, r, now)})
            continue
        for s in _slots(r, _live_doses(db, cid, r["id"]), now):
            rows.append({"order_id": r["id"], "patient_id": r["patient_id"], "name": f"{r['first_name']} {r['last_name']}", "ward": r["ward"] or "",
                         "bed": r["bed"] or "", "medicine": r["name"], "strength": r["strength"], "dose": r["dose"], "controlled": r["controlled"], **s})
    rows.sort(key=lambda x: (x["due_at"], (x["ward"] or "").lower(), (x["bed"] or "").lower(), x["order_id"]))
    counts = {"due": 0, "overdue": 0, "done": 0, "later": 0}
    for x in rows:
        counts["done" if x["state"] in OUTCOMES else x["state"]] += 1
    wards = [dict(w) for w in db.execute("SELECT id, name FROM wards WHERE clinic_id = ? ORDER BY lower(name), id", (cid,)).fetchall()]
    prn.sort(key=lambda x: ((x["ward"] or "").lower(), (x["bed"] or "").lower(), x["order_id"]))
    return {"rows": rows, "prn": prn, "counts": counts, "wards": wards, "ward": dict(ward) if ward else None, "now": to_str(now)}
