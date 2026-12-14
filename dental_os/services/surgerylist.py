"""The waiting list for surgery (version 0.114). A clinician puts a person on the list for a procedure with a priority, and optionally a surgeon
and a short note. The priorities are those of the Federation of Surgical Specialty Associations' clinical guide to surgical prioritisation (2020):

  P1a  within 24 hours        P1b  within 72 hours        P2  within a month (counted here as 30 days)
  P3   within three months (counted here as 90 days)      P4  can wait longer than three months (no target)

The time counts from the day the priority was set, so a changed priority starts its own clock (as NHS England counts P2). Booking a theatre case
from the list takes the person off it; if that case is later cancelled, the person goes back on the list with their place and priority. An entry
can be removed with a reason from a fixed list. The list is a record and a prompt: who goes first is the clinicians' decision.
Audit entries say what happened (a priority or a reason), never the procedure, the note or a name."""
from datetime import date, timedelta

from . import audit, patients as P, theatre as T
from .timeutil import now_local

PRIORITIES = {"p1a": "P1a: within 24 hours", "p1b": "P1b: within 72 hours", "p2": "P2: within a month", "p3": "P3: within three months",
              "p4": "P4: can wait longer than three months"}
LIMIT_DAYS = {"p1a": 1, "p1b": 3, "p2": 30, "p3": 90, "p4": None}
THEATRE_PRIORITY = {"p1a": "emergency", "p1b": "urgent", "p2": "urgent", "p3": "elective", "p4": "elective"}
REMOVE_REASONS = {"done": "Done another way", "no_longer_needed": "No longer needed", "declined": "The person declined",
                  "elsewhere": "Treated elsewhere", "died": "The person died", "other": "Other"}
MAX_NOTE = 300


class WaitingError(Exception):
    pass


def _today(clinic, now):
    return (now or now_local(clinic["timezone"])).date()


def _is_id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _priority(value):
    if not isinstance(value, str) or value not in PRIORITIES:
        raise WaitingError("Pick the priority, from the list.")
    return value


def get(db, cid, entry_id):
    if not _is_id(entry_id):
        return None
    return db.execute("SELECT * FROM surgery_waiting WHERE id = ? AND clinic_id = ?", (entry_id, cid)).fetchone()


def _entry(db, clinic, entry_id):
    row = get(db, clinic["id"], entry_id)
    if not row:
        raise WaitingError("That waiting list entry was not found.")
    return row


def add(db, clinic, user, pid, procedure, priority, surgeon_id=None, note="", now=None):
    """Put a person on the list. Returns the entry's id. Nothing is stored when it is refused."""
    cid, today = clinic["id"], _today(clinic, now)
    person = P.get(db, cid, pid) if _is_id(pid) else None
    if not person:
        raise WaitingError("That person was not found.")
    if person["anonymised_on"]:
        raise WaitingError("That person has been anonymised.")
    try:
        procedure = T._procedure(procedure)
        if surgeon_id is not None:
            T._clinician(db, cid, surgeon_id, "surgeon")
    except T.TheatreError as exc:
        raise WaitingError(str(exc))
    priority = _priority(priority)
    note = note.strip() if isinstance(note, str) else ""
    if len(note) > MAX_NOTE:
        raise WaitingError("Keep the note to 300 characters or fewer.")
    if db.execute("""SELECT 1 FROM surgery_waiting WHERE clinic_id = ? AND patient_id = ? AND status IN ('waiting','booked')
                     AND lower(procedure_name) = lower(?)""", (cid, pid, procedure)).fetchone():
        raise WaitingError("This person is already on the list for that procedure.")
    eid = db.execute("""INSERT INTO surgery_waiting(clinic_id, patient_id, procedure_name, priority, priority_set_on, surgeon_provider_id, note, listed_on, listed_by)
                        VALUES (?,?,?,?,?,?,?,?,?)""", (cid, pid, procedure, priority, today.isoformat(), surgeon_id, note, today.isoformat(), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "theatre.waiting.add", "surgery_waiting", eid, priority)
    return eid


def reprioritise(db, clinic, user, entry_id, priority, now=None):
    """Change the priority of a person who is waiting. Its clock starts again from today."""
    cid, today = clinic["id"], _today(clinic, now)
    row = _entry(db, clinic, entry_id)
    if row["status"] != "waiting":
        raise WaitingError("Only a person who is waiting can have their priority changed.")
    priority = _priority(priority)
    if priority == row["priority"]:
        raise WaitingError("That is already the priority.")
    n = db.execute("UPDATE surgery_waiting SET priority = ?, priority_set_on = ? WHERE id = ? AND clinic_id = ? AND status = 'waiting'",
                   (priority, today.isoformat(), entry_id, cid)).rowcount
    if n != 1:
        raise WaitingError("That entry has just changed. Look at it again.")
    audit.log(db, cid, user["id"], "theatre.waiting.priority", "surgery_waiting", entry_id, f"{row['priority']}:{priority}")


def book(db, clinic, user, entry_id, theatre_id, start, minutes, surgeon_id=None, anaesthetist_id=None, now=None):
    """Book a theatre case for a person who is waiting, with the entry's procedure and a theatre priority that follows its own. The surgeon is the
    entry's unless another is given. Returns the case id."""
    cid = clinic["id"]
    row = _entry(db, clinic, entry_id)
    if row["status"] != "waiting":
        raise WaitingError("That person is not waiting for this procedure any more.")
    surgeon = surgeon_id if surgeon_id is not None else row["surgeon_provider_id"]
    if surgeon is None:
        raise WaitingError("Pick the surgeon.")
    try:
        case_id = T.book(db, clinic, user, row["patient_id"], theatre_id, row["procedure_name"], THEATRE_PRIORITY[row["priority"]], surgeon, start, minutes,
                         anaesthetist_id=anaesthetist_id, now=now)
    except T.TheatreError as exc:
        raise WaitingError(str(exc))
    when = db.execute("SELECT created_at FROM theatre_cases WHERE id = ?", (case_id,)).fetchone()[0]
    n = db.execute("UPDATE surgery_waiting SET status = 'booked', case_id = ?, booked_at = ? WHERE id = ? AND clinic_id = ? AND status = 'waiting'",
                   (case_id, when, entry_id, cid)).rowcount
    if n != 1:
        raise WaitingError("That entry has just changed. Look at it again.")
    audit.log(db, cid, user["id"], "theatre.waiting.book", "surgery_waiting", entry_id, str(case_id))
    return case_id


def case_cancelled(db, cid, case_id):
    """A theatre case was cancelled: a person booked from the list goes back on it, with the place and priority they had."""
    db.execute("UPDATE surgery_waiting SET status = 'waiting', case_id = NULL, booked_at = NULL WHERE clinic_id = ? AND case_id = ? AND status = 'booked'",
               (cid, case_id))


def remove(db, clinic, user, entry_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    row = _entry(db, clinic, entry_id)
    if row["status"] != "waiting":
        raise WaitingError("Only a person who is waiting can be taken off the list. Cancel the theatre case first.")
    if not isinstance(reason, str) or reason not in REMOVE_REASONS:
        raise WaitingError("Pick why the person is taken off the list, from the list.")
    n = db.execute("""UPDATE surgery_waiting SET status = 'removed', removed_reason = ?, removed_at = ?, removed_by = ?
                      WHERE id = ? AND clinic_id = ? AND status = 'waiting'""", (reason, today.isoformat(), user["id"], entry_id, cid)).rowcount
    if n != 1:
        raise WaitingError("That entry has just changed. Look at it again.")
    audit.log(db, cid, user["id"], "theatre.waiting.remove", "surgery_waiting", entry_id, reason)


def _timing(row, today):
    """Days waited since listing, the date the priority's target falls on (None for P4) and how many days past it today is."""
    listed = date.fromisoformat(row["listed_on"])
    limit = LIMIT_DAYS[row["priority"]]
    due = date.fromisoformat(row["priority_set_on"]) + timedelta(days=limit) if limit is not None else None
    over = (today - due).days if due and today > due else 0
    return {"days_waited": (today - listed).days, "due_on": due.isoformat() if due else None, "days_over": over}


_ROWS = """SELECT w.*, p.first_name, p.last_name, sp.name AS surgeon FROM surgery_waiting w
           JOIN patients p ON p.id = w.patient_id AND p.clinic_id = w.clinic_id LEFT JOIN providers sp ON sp.id = w.surgeon_provider_id
           WHERE w.clinic_id = ?"""


def waiting_list(db, clinic, priority=None, now=None):
    """Everyone waiting, soonest target first (P4 last, longest waiting first), with counts per priority and how many are past their target."""
    cid, today = clinic["id"], _today(clinic, now)
    sql, args = _ROWS + " AND w.status = 'waiting'", [cid]
    if priority is not None:
        sql += " AND w.priority = ?"
        args.append(_priority(priority))
    rows = [dict(r, **_timing(r, today)) for r in db.execute(sql, args).fetchall()]
    rows.sort(key=lambda r: (r["due_on"] is None, r["due_on"] or "", r["listed_on"], r["id"]))
    counts = {k: 0 for k in PRIORITIES}
    for r in db.execute("SELECT priority, COUNT(*) FROM surgery_waiting WHERE clinic_id = ? AND status = 'waiting' GROUP BY priority", (cid,)):
        counts[r[0]] = r[1]
    return {"rows": rows, "counts": counts, "waiting": sum(counts.values()), "over": sum(1 for r in rows if r["days_over"] > 0), "today": today.isoformat()}


def for_patient(db, clinic, pid, now=None):
    today = _today(clinic, now)
    return [dict(r, **_timing(r, today)) for r in db.execute(_ROWS + " AND w.patient_id = ? ORDER BY w.listed_on DESC, w.id DESC",
                                                             (clinic["id"], pid)).fetchall()]
