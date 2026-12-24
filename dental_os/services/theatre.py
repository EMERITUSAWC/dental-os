"""Theatre (version 0.87). A manager sets up the clinic's operating theatres. Clinical staff book a case: a person, a procedure, a theatre, a surgeon (and
an anaesthetist if there is one), a planned time and a planned length. The case then moves through seven steps, each in order and each with its time:

  bring_in      the person comes into the theatre (they must be here, as a day case, an inpatient or an emergency)
  sign_in       the safety check before anaesthesia
  time_out      the safety check before the first cut
  start         the operation starts
  end           the operation ends
  sign_out      the safety check before the person leaves
  patient_out   the person leaves the theatre, and the case is done

The rules that keep the record honest: a theatre, a clinician and a person are never in two live cases whose planned times overlap, one theatre holds one
person at a time and a person is in one theatre at a time (the database refuses both even if this code were bypassed), the operation cannot start before
both checks are done, a case cannot be cancelled once the operation has started, and a visit cannot be finished while the person is still in theatre.
Audit entries say what happened and never carry the words typed for a name or a procedure, or the times typed."""
from datetime import timedelta

from . import audit, patients as P
from .billing import _begin
from .timeutil import now_local, parse_date, parse_dt, to_str

PRIORITIES = {"elective": "Elective", "urgent": "Urgent", "emergency": "Emergency"}
CANCEL_REASONS = {"unwell": "Person unwell", "did_not_come": "Person did not come", "no_bed": "No bed available",
                  "theatre_unavailable": "Theatre not available", "surgeon_unavailable": "Surgeon not available", "other": "Other"}
STATUS_WORDS = {"booked": "Booked", "in_theatre": "In theatre", "operating": "Operating", "finished": "Operation finished", "done": "Done", "cancelled": "Cancelled"}
STEPS = ("bring_in", "sign_in", "time_out", "start", "end", "sign_out", "patient_out")
STEP_WORDS = {"bring_in": "Bring in", "sign_in": "Sign in check", "time_out": "Time out check", "start": "Start operation", "end": "End operation",
              "sign_out": "Sign out check", "patient_out": "Person out"}
STEP_COLUMNS = ("patient_in_at", "signed_in_at", "time_out_at", "started_at", "ended_at", "signed_out_at", "patient_out_at")
STEP_STATUS = {"bring_in": "in_theatre", "start": "operating", "end": "finished", "patient_out": "done"}       # the others leave the status as it is
SIGNED_BY = {"sign_in": "signed_in_by", "time_out": "time_out_by", "sign_out": "signed_out_by"}
LIVE = ("booked", "in_theatre", "operating", "finished")
IN_THEATRE = ("in_theatre", "operating", "finished")
BED_TYPES = ("day_case", "inpatient", "emergency")                       # an outpatient is seen and goes home, so does not come to theatre
MAX_NAME, MAX_PROCEDURE, MIN_MINUTES, MAX_MINUTES, MAX_DAYS, LATE_MINUTES = 60, 120, 5, 720, 366, 15
TIME_HELP = "Give the time as 2026-12-31 14:30."


class TheatreError(Exception):
    pass


def _now(clinic, now):
    return now or now_local(clinic["timezone"])


def _in(*items):
    return ",".join("'" + item + "'" for item in items)


_LIVE_SQL, _IN_THEATRE_SQL = _in(*LIVE), _in(*IN_THEATRE)


# ----------------------------------------------------------------------------------------------------------------------------- theatres
def _name(value):
    value = value.strip() if isinstance(value, str) else ""
    if not value:
        raise TheatreError("Give the theatre name.")
    if len(value) > MAX_NAME:
        raise TheatreError("Keep the theatre name to 60 characters or fewer.")
    return value


def get_theatre(db, cid, tid):
    return db.execute("SELECT * FROM theatres WHERE id = ? AND clinic_id = ?", (tid, cid)).fetchone() if isinstance(tid, int) and not isinstance(tid, bool) else None


def _theatre(db, clinic, tid):
    row = get_theatre(db, clinic["id"], tid)
    if not row:
        raise TheatreError("That theatre was not found.")
    return row


def _free_name(db, cid, name, own=0):
    if db.execute("SELECT 1 FROM theatres WHERE clinic_id = ? AND lower(name) = lower(?) AND id != ?", (cid, name, own)).fetchone():
        raise TheatreError("This clinic already has a theatre with that name.")


def add_theatre(db, clinic, user, name):
    cid = clinic["id"]
    name = _name(name)
    _free_name(db, cid, name)
    tid = db.execute("INSERT INTO theatres(clinic_id, name) VALUES (?,?)", (cid, name)).lastrowid
    audit.log(db, cid, user["id"], "theatre.add", "theatre", tid, "")
    return tid


def rename_theatre(db, clinic, user, tid, name):
    cid = clinic["id"]
    _theatre(db, clinic, tid)
    name = _name(name)
    _free_name(db, cid, name, own=tid)
    db.execute("UPDATE theatres SET name = ? WHERE id = ? AND clinic_id = ?", (name, tid, cid))
    audit.log(db, cid, user["id"], "theatre.rename", "theatre", tid, "")


def set_active(db, clinic, user, tid, active):
    """Put a theatre in or out of use. One with cases that are not finished cannot be taken out of use."""
    cid = clinic["id"]
    _theatre(db, clinic, tid)
    if not active and db.execute(f"SELECT 1 FROM theatre_cases WHERE clinic_id = ? AND theatre_id = ? AND status IN ({_LIVE_SQL})", (cid, tid)).fetchone():
        raise TheatreError("This theatre has cases that are not finished. Finish or cancel them first.")
    db.execute("UPDATE theatres SET active = ? WHERE id = ? AND clinic_id = ?", (1 if active else 0, tid, cid))
    audit.log(db, cid, user["id"], "theatre.use" if active else "theatre.unuse", "theatre", tid, "")


def theatres(db, cid):
    return db.execute("SELECT * FROM theatres WHERE clinic_id = ? ORDER BY lower(name), id", (cid,)).fetchall()


# ----------------------------------------------------------------------------------------------------------------------------- booking
def get(db, cid, case_id):
    return db.execute("SELECT * FROM theatre_cases WHERE id = ? AND clinic_id = ?", (case_id, cid)).fetchone() if isinstance(case_id, int) and not isinstance(case_id, bool) else None


def _case(db, clinic, case_id):
    row = get(db, clinic["id"], case_id)
    if not row:
        raise TheatreError("That case was not found.")
    return row


def _procedure(value):
    value = value.strip() if isinstance(value, str) else ""
    if not value:
        raise TheatreError("Give the procedure.")
    if len(value) > MAX_PROCEDURE:
        raise TheatreError("Keep the procedure to 120 characters or fewer.")
    return value


NOT_FOUND = {"surgeon": "That surgeon was not found in this clinic.", "anaesthetist": "That anaesthetist was not found in this clinic."}
CLASH = {"surgeon": "That surgeon is already in another case at that time.", "anaesthetist": "That anaesthetist is already in another case at that time."}


def _clinician(db, cid, provider_id, role):
    if isinstance(provider_id, bool) or not isinstance(provider_id, int) or \
            not db.execute("SELECT 1 FROM providers WHERE id = ? AND clinic_id = ? AND active = 1", (provider_id, cid)).fetchone():
        raise TheatreError(NOT_FOUND[role])
    return provider_id


def _time(text):
    """A time typed as 2026-12-31 14:30 (the browser's 2026-12-31T14:30 too). Anything looser is refused."""
    if not isinstance(text, str):
        raise TheatreError(TIME_HELP)
    text = text.strip().replace("T", " ")
    try:
        when = parse_dt(text)
    except ValueError:
        raise TheatreError(TIME_HELP)
    if to_str(when) != text:
        raise TheatreError(TIME_HELP)
    return when


def _minutes(value):
    if isinstance(value, bool) or not isinstance(value, int) or not MIN_MINUTES <= value <= MAX_MINUTES:
        raise TheatreError("Give the planned length as a whole number of minutes, from 5 to 720.")
    return value


def _plan(start, minutes, now):
    """The planned start and end as text, after the checks that belong to every booking and every move."""
    begin = _time(start)
    minutes = _minutes(minutes)
    if begin < now.replace(second=0, microsecond=0):
        raise TheatreError("The case cannot be planned for a time that has already gone.")
    return to_str(begin), to_str(begin + timedelta(minutes=minutes)), minutes


def _no_clash(db, cid, theatre_id, pid, surgeon, anaesthetist, first, last, own=0):
    """Refuse a plan that overlaps a live case of the same theatre, clinician or person. Touching (one ends as the next starts) is fine."""
    base = f"SELECT 1 FROM theatre_cases WHERE clinic_id = ? AND status IN ({_LIVE_SQL}) AND id != ? AND planned_start < ? AND planned_end > ?"
    args = (cid, own, last, first)
    if db.execute(base + " AND theatre_id = ?", args + (theatre_id,)).fetchone():
        raise TheatreError("That theatre is already booked at that time.")
    for who, role in ((surgeon, "surgeon"), (anaesthetist, "anaesthetist")):
        if who and db.execute(base + " AND (surgeon_provider_id = ? OR anaesthetist_provider_id = ?)", args + (who, who)).fetchone():
            raise TheatreError(CLASH[role])
    if db.execute(base + " AND patient_id = ?", args + (pid,)).fetchone():
        raise TheatreError("That person already has a case at that time.")


def book(db, clinic, user, pid, theatre_id, procedure, priority, surgeon_id, start, minutes, anaesthetist_id=None, now=None):
    """Book a case. Returns its id. Nothing is stored when it is refused."""
    cid, now = clinic["id"], _now(clinic, now)
    person = P.get(db, cid, pid) if isinstance(pid, int) and not isinstance(pid, bool) else None
    if not person:
        raise TheatreError("That person was not found.")
    if person["anonymised_on"]:
        raise TheatreError("That person has been anonymised.")
    theatre = _theatre(db, clinic, theatre_id)
    if not theatre["active"]:
        raise TheatreError("That theatre is out of use.")
    procedure = _procedure(procedure)
    if not isinstance(priority, str) or priority not in PRIORITIES:
        raise TheatreError("Pick how urgent the case is, from the list.")
    surgeon = _clinician(db, cid, surgeon_id, "surgeon")
    anaesthetist = _clinician(db, cid, anaesthetist_id, "anaesthetist") if anaesthetist_id is not None else None
    if anaesthetist == surgeon:
        raise TheatreError("The surgeon and the anaesthetist must be different people.")
    first, last, minutes = _plan(start, minutes, now)
    _no_clash(db, cid, theatre_id, pid, surgeon, anaesthetist, first, last)
    case_id = db.execute("""INSERT INTO theatre_cases(clinic_id, patient_id, theatre_id, procedure_name, priority, surgeon_provider_id, anaesthetist_provider_id,
                            planned_start, planned_minutes, planned_end, created_by) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                         (cid, pid, theatre_id, procedure, priority, surgeon, anaesthetist, first, minutes, last, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "theatre.book", "theatre_case", case_id, priority)
    return case_id


def reschedule(db, clinic, user, case_id, theatre_id, start, minutes, now=None):
    """Move a booked case to another theatre, time or length. Once the person is in, the case can no longer be moved."""
    cid, now = clinic["id"], _now(clinic, now)
    row = _case(db, clinic, case_id)
    if row["status"] != "booked":
        raise TheatreError("Only a case that is still booked can be moved.")
    theatre = _theatre(db, clinic, theatre_id)
    if not theatre["active"]:
        raise TheatreError("That theatre is out of use.")
    first, last, minutes = _plan(start, minutes, now)
    _no_clash(db, cid, theatre_id, row["patient_id"], row["surgeon_provider_id"], row["anaesthetist_provider_id"], first, last, own=case_id)
    db.execute("""UPDATE theatre_cases SET theatre_id = ?, planned_start = ?, planned_minutes = ?, planned_end = ?, updated_at = datetime('now')
                  WHERE id = ? AND clinic_id = ? AND status = 'booked'""", (theatre_id, first, minutes, last, case_id, cid))
    audit.log(db, cid, user["id"], "theatre.reschedule", "theatre_case", case_id, "")


# ----------------------------------------------------------------------------------------------------------------------------- the steps
_ALREADY = {"bring_in": "The person is already in the theatre.", "sign_in": "The sign in check is already done.",
            "time_out": "The time out check is already done.", "start": "The operation has already started.",
            "end": "The operation has already finished.", "sign_out": "The sign out check is already done.",
            "patient_out": "The person has already left the theatre."}


def _order(step, done):
    """The reason this step cannot be done yet (done is how many steps are done), or None when it is next."""
    i = STEPS.index(step)
    if done > i:
        return _ALREADY[step]
    if done == i:
        return None
    if step in ("sign_in", "time_out", "start") and done == 0:
        return "Bring the person into the theatre first."
    if step == "time_out":
        return "Do the sign in check first."
    if step == "start":
        return "Do the sign in check and the time out check first."
    if step == "end":
        return "The operation has not started."
    if step == "patient_out" and done == 5:
        return "Do the sign out check first."
    return "The operation has not finished."


def next_step(case):
    """The step that comes next for a case, or None when it is done or cancelled."""
    if case["status"] in ("cancelled", "done"):
        return None
    return STEPS[sum(1 for column in STEP_COLUMNS if case[column])]


def _when(at, now, floor, too_early):
    if at in (None, ""):
        when = now.replace(second=0, microsecond=0)
    else:
        when = _time(at)
    if when < parse_dt(floor):
        raise TheatreError(too_early)
    if when > now:
        raise TheatreError("The time cannot be in the future.")
    return when


def _here(db, cid, pid):
    """The visit that is going on and lets a person come into theatre, the latest if there are several."""
    return db.execute(f"""SELECT * FROM visits WHERE clinic_id = ? AND patient_id = ? AND status = 'in' AND visit_type IN ({_in(*BED_TYPES)})
                          ORDER BY arrived_at DESC, id DESC LIMIT 1""", (cid, pid)).fetchone()


def _step(db, clinic, user, case_id, step, at, now):
    cid, now = clinic["id"], _now(clinic, now)
    row = _case(db, clinic, case_id)
    if row["status"] == "cancelled":
        raise TheatreError("That case is cancelled.")
    done = sum(1 for column in STEP_COLUMNS if row[column])
    why = _order(step, done)
    if why:
        raise TheatreError(why)
    sets, args = [], []
    if step == "bring_in":
        visit = _here(db, cid, row["patient_id"])
        if not visit:
            raise TheatreError("The person must be here, as a day case, an inpatient or an emergency, before coming into theatre.")
        if db.execute(f"SELECT 1 FROM theatre_cases WHERE clinic_id = ? AND patient_id = ? AND status IN ({_IN_THEATRE_SQL})", (cid, row["patient_id"])).fetchone():
            raise TheatreError("That person is already in a theatre.")
        if not db.execute("SELECT active FROM theatres WHERE id = ? AND clinic_id = ?", (row["theatre_id"], cid)).fetchone()["active"]:
            raise TheatreError("That theatre is out of use.")
        if db.execute(f"SELECT 1 FROM theatre_cases WHERE clinic_id = ? AND theatre_id = ? AND status IN ({_IN_THEATRE_SQL})", (cid, row["theatre_id"])).fetchone():
            raise TheatreError("That theatre is in use by another case. Wait until that person has left.")
        when = _when(at, now, visit["arrived_at"], "The time cannot be before the person arrived.")
        sets.append("visit_id = ?")
        args.append(visit["id"])
    else:
        when = _when(at, now, row[STEP_COLUMNS[STEPS.index(step) - 1]], "The time cannot be before the one before it.")
    if step == "sign_out":
        from . import surgicalcounts
        surgicalcounts.gate(db, cid, case_id)                                  # 0.180: counts must be correct or resolved once started
    sets.append(STEP_COLUMNS[STEPS.index(step)] + " = ?")
    args.append(to_str(when))
    if step in SIGNED_BY:
        sets.append(SIGNED_BY[step] + " = ?")
        args.append(user["id"])
    if step in STEP_STATUS:
        sets.append("status = ?")
        args.append(STEP_STATUS[step])
    n = db.execute(f"UPDATE theatre_cases SET {', '.join(sets)}, updated_at = datetime('now') WHERE id = ? AND clinic_id = ? AND status = ?",
                   (*args, case_id, cid, row["status"])).rowcount
    if n != 1:
        raise TheatreError("That case has just changed. Look at it again.")
    audit.log(db, cid, user["id"], "theatre." + step, "theatre_case", case_id, "")


def bring_in(db, clinic, user, case_id, at=None, now=None):
    _step(db, clinic, user, case_id, "bring_in", at, now)


CHECKLIST_NEEDED = "This clinic asks the WHO checklist questions at this step. Answer them to do the step."


def checklist_required(db, cid):
    """0.225: whether sign in, time out and sign out can only be done by answering the WHO checklist questions (services/whochecklist.py)."""
    row = db.execute("SELECT checklist_required FROM theatre_rules WHERE clinic_id = ?", (cid,)).fetchone()
    return bool(row and row["checklist_required"])


def set_checklist_required(db, clinic, user, on):
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise TheatreError("Only a manager can change the theatre rules.")
    if not isinstance(on, bool):
        raise TheatreError("Choose whether the checklist questions are needed.")
    if db.execute("SELECT 1 FROM theatre_rules WHERE clinic_id = ?", (cid,)).fetchone():
        db.execute("UPDATE theatre_rules SET checklist_required = ?, changed_by = ?, changed_at = datetime('now') WHERE clinic_id = ?",
                   (int(on), user["id"], cid))
    else:
        db.execute("INSERT INTO theatre_rules(clinic_id, checklist_required, changed_by) VALUES (?,?,?)", (cid, int(on), user["id"]))
    audit.log(db, cid, user["id"], "theatre.checklist_rule", "clinic", cid, "required" if on else "optional")


def _checklist_gate(db, clinic, checked):
    if not checked and checklist_required(db, clinic["id"]):
        raise TheatreError(CHECKLIST_NEEDED)


def sign_in(db, clinic, user, case_id, at=None, now=None, checked=False):
    _checklist_gate(db, clinic, checked)
    _step(db, clinic, user, case_id, "sign_in", at, now)


def time_out(db, clinic, user, case_id, at=None, now=None, checked=False):
    _checklist_gate(db, clinic, checked)
    _step(db, clinic, user, case_id, "time_out", at, now)


def start(db, clinic, user, case_id, at=None, now=None):
    _step(db, clinic, user, case_id, "start", at, now)


def end(db, clinic, user, case_id, at=None, now=None):
    _step(db, clinic, user, case_id, "end", at, now)


def sign_out(db, clinic, user, case_id, at=None, now=None, checked=False):
    _checklist_gate(db, clinic, checked)
    _step(db, clinic, user, case_id, "sign_out", at, now)


def patient_out(db, clinic, user, case_id, at=None, now=None):
    _step(db, clinic, user, case_id, "patient_out", at, now)


def cancel(db, clinic, user, case_id, reason_code, now=None):
    """Cancel a case that has not started. A person already in theatre can be taken out of the plan too, which frees the theatre."""
    cid, now = clinic["id"], _now(clinic, now)
    row = _case(db, clinic, case_id)
    if row["status"] == "cancelled":
        raise TheatreError("That case is already cancelled.")
    if not isinstance(reason_code, str) or reason_code not in CANCEL_REASONS:
        raise TheatreError("Pick why the case is cancelled, from the list.")
    if row["status"] not in ("booked", "in_theatre"):
        raise TheatreError("A case cannot be cancelled once the operation has started.")
    n = db.execute("""UPDATE theatre_cases SET status = 'cancelled', cancel_reason = ?, cancelled_at = ?, cancelled_by = ?, updated_at = datetime('now')
                      WHERE id = ? AND clinic_id = ? AND status = ?""", (reason_code, to_str(now.replace(second=0, microsecond=0)), user["id"], case_id, cid, row["status"])).rowcount
    if n != 1:
        raise TheatreError("That case has just changed. Look at it again.")
    audit.log(db, cid, user["id"], "theatre.cancel", "theatre_case", case_id, reason_code)
    from . import surgerylist                                          # 0.114: a person booked from the waiting list goes back on it
    surgerylist.case_cancelled(db, cid, case_id)


# ----------------------------------------------------------------------------------------------------------------------------- lists and figures
_CASES = """SELECT c.*, t.name AS theatre, p.first_name, p.last_name, sp.name AS surgeon, ap.name AS anaesthetist
            FROM theatre_cases c JOIN theatres t ON t.id = c.theatre_id AND t.clinic_id = c.clinic_id
            JOIN patients p ON p.id = c.patient_id AND p.clinic_id = c.clinic_id
            JOIN providers sp ON sp.id = c.surgeon_provider_id LEFT JOIN providers ap ON ap.id = c.anaesthetist_provider_id"""


def _day(text):
    try:
        day = parse_date(text) if isinstance(text, str) else None
    except ValueError:
        day = None
    if day is None or day.isoformat() != text:
        raise TheatreError("Give both dates as 2026-12-31.")
    return day


def _minutes_between(first, last):
    return int((last - first).total_seconds() // 60)


MAX_LATE_MINUTES = 120


def late_minutes(db, cid):
    """The clinic's late-start limit in minutes (0.218); 15 when it has not set one."""
    row = db.execute("SELECT late_minutes FROM theatre_settings WHERE clinic_id = ?", (cid,)).fetchone()
    return row["late_minutes"] if row else LATE_MINUTES


def set_late_minutes(db, clinic, user, text, now=None):
    """Set how many minutes after the planned time a start counts as late, from 1 to 120. Blank goes back to 15."""
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise TheatreError("Only a manager can set the late-start limit.")
    text = text.strip() if isinstance(text, str) else None
    now = _now(clinic, now)
    _begin(db)
    if text == "":
        db.execute("DELETE FROM theatre_settings WHERE clinic_id = ?", (cid,))
        audit.log(db, cid, user["id"], "theatre.late_limit", "clinic", cid, "default")
        return
    if text is None or not (text.isascii() and text.isdigit()) or not 1 <= int(text) <= MAX_LATE_MINUTES:
        raise TheatreError("Give the late-start limit as whole minutes from 1 to 120, or leave it blank for 15.")
    db.execute("""INSERT INTO theatre_settings(clinic_id, late_minutes, changed_at, changed_by) VALUES (?,?,?,?)
                  ON CONFLICT(clinic_id) DO UPDATE SET late_minutes = excluded.late_minutes, changed_at = excluded.changed_at,
                  changed_by = excluded.changed_by""", (cid, int(text), to_str(now), user["id"]))
    audit.log(db, cid, user["id"], "theatre.late_limit", "clinic", cid, text)


def day(db, clinic, date=None, now=None):
    """The list for one day: every theatre in use (or with a case that day), and its cases in time order."""
    cid, now = clinic["id"], _now(clinic, now)
    if date in (None, ""):
        date = now.date().isoformat()
    try:
        chosen = _day(date)
    except TheatreError:
        raise TheatreError("Give the date as 2026-12-31.")
    rows = [dict(r) for r in db.execute(_CASES + " WHERE c.clinic_id = ? AND substr(c.planned_start, 1, 10) = ? ORDER BY c.planned_start, c.id", (cid, date)).fetchall()]
    counts = {"total": len(rows), "booked": 0, "in_progress": 0, "done": 0, "cancelled": 0}
    limit = late_minutes(db, cid)
    for r in rows:
        r["late"] = r["status"] == "booked" and now > parse_dt(r["planned_start"]) + timedelta(minutes=limit)
        counts["booked" if r["status"] == "booked" else "in_progress" if r["status"] in IN_THEATRE else r["status"]] += 1
    listed = []
    for t in theatres(db, cid):
        cases = [r for r in rows if r["theatre_id"] == t["id"]]
        if t["active"] or cases:
            listed.append({"theatre": dict(t), "cases": cases})
    return {"date": date, "previous": (chosen - timedelta(days=1)).isoformat(), "next": (chosen + timedelta(days=1)).isoformat(), "theatres": listed, "counts": counts,
            "late_minutes": limit}


def for_patient(db, cid, pid, limit=100):
    """One person's theatre cases, newest first."""
    return [dict(r) for r in db.execute(_CASES + " WHERE c.clinic_id = ? AND c.patient_id = ? ORDER BY c.planned_start DESC, c.id DESC LIMIT ?", (cid, pid, limit)).fetchall()]


def _pct(part, whole):
    return round(part * 100.0 / whole, 1) if whole else None


def report(db, clinic, start, end):
    """Figures for every case planned from the first day to the last day, both included."""
    cid = clinic["id"]
    limit = late_minutes(db, cid)
    first, last = _day(start), _day(end)
    if first > last:
        raise TheatreError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise TheatreError("Pick a range of one year or less.")
    rows = db.execute(_CASES + " WHERE c.clinic_id = ? AND substr(c.planned_start, 1, 10) BETWEEN ? AND ? ORDER BY c.planned_start, c.id", (cid, start, end)).fetchall()
    reasons = {code: 0 for code in CANCEL_REASONS}
    priorities = {code: 0 for code in PRIORITIES}
    per = {}
    done = cancelled = still_open = late = overruns = operating = planned = 0
    for r in rows:
        priorities[r["priority"]] += 1
        slot = per.setdefault(r["theatre_id"], {"name": r["theatre"], "booked": 0, "done": 0, "operating_minutes": 0})
        slot["booked"] += 1
        if r["status"] == "cancelled":
            cancelled += 1
            reasons[r["cancel_reason"]] += 1
        elif r["status"] == "done":
            done += 1
            actual = _minutes_between(parse_dt(r["started_at"]), parse_dt(r["ended_at"]))
            operating += actual
            planned += r["planned_minutes"]
            overruns += actual > r["planned_minutes"]
            late += parse_dt(r["started_at"]) > parse_dt(r["planned_start"]) + timedelta(minutes=limit)
            slot["done"] += 1
            slot["operating_minutes"] += actual
        else:
            still_open += 1
    booked = len(rows)
    return {"start": start, "end": end, "booked": booked, "done": done, "cancelled": cancelled, "open": still_open, "cancelled_pct": _pct(cancelled, booked),
            "cancel_reasons": reasons, "by_priority": priorities, "late_starts": late, "on_time_pct": _pct(done - late, done), "overruns": overruns,
            "overrun_pct": _pct(overruns, done), "operating_minutes": operating, "planned_minutes": planned,
            "average_minutes": round(operating / done, 1) if done else None, "by_theatre": sorted(per.values(), key=lambda s: s["name"].lower()),
            "late_minutes": limit}
