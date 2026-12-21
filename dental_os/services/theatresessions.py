"""Theatre sessions and how much of them was used (version 0.184).

A session is a block of time a theatre is staffed and open for cases: a theatre, a day, a start and an end, and the surgeon whose list it is (or
none, for a shared list). A manager plans sessions, one day or the same day of the week for up to 12 weeks, and can cancel one with a reason
from a fixed list. Two planned sessions in one theatre cannot overlap.

Each session's use is worked out from the cases done in that theatre (0.87). The touch time of a case runs from when the person was brought in
to when they left the theatre. Capped utilisation counts touch time only inside the planned session, as a share of the session's planned time,
so an overrun does not make a list look fuller than it was ("Capped theatre utilisation refers to total touchtime being calculated only within
the planned session time", Anaesthesiology and Perioperative Science, 2024). The uncapped figure counts the whole touch time of the cases that
fell in the session. A late start is a first case brought in more than 15 minutes after the session began, and an early finish a last case out
more than 15 minutes before it ended, the same 15 minutes the theatre report already uses for a late start. An overrun is a last case out after
the end. A session holds no patient data. The audit trail says what happened, never anything typed."""
from datetime import datetime, timedelta

from . import audit, permissions
from .billing import _begin
from .theatre import MAX_DAYS, late_minutes, TheatreError, _day, _minutes_between, _now, _pct
from .timeutil import parse_dt

CANCEL_REASONS = {"no_surgeon": "No surgeon available", "no_anaesthetist": "No anaesthetist available", "no_staff": "Not enough theatre staff",
                  "not_ready": "Theatre or equipment not ready", "closed": "Public holiday or closure", "no_cases": "No cases to book", "other": "Other reason"}
MAX_WEEKS = 12


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _clock(text):
    """A time of day typed as 08:30."""
    if not isinstance(text, str):
        raise TheatreError("Give the times as 08:30.")
    text = text.strip()
    try:
        t = datetime.strptime(text, "%H:%M")
    except ValueError:
        raise TheatreError("Give the times as 08:30.")
    if t.strftime("%H:%M") != text:
        raise TheatreError("Give the times as 08:30.")
    return text


def _manager(user):
    if not user or user["role"] != "manager":
        raise TheatreError("Only a manager can plan theatre sessions.")


def add(db, clinic, user, theatre_id, day, starts, ends, surgeon_id=None, weeks=1):
    """Plan a session, or the same session on the same day of the week for `weeks` weeks. All or none. Returns the new ids."""
    cid = clinic["id"]
    _manager(user)
    if not _id(theatre_id) or not db.execute("SELECT 1 FROM theatres WHERE id = ? AND clinic_id = ? AND active = 1", (theatre_id, cid)).fetchone():
        raise TheatreError("Pick a theatre in use.")
    try:
        first = _day(day)
    except TheatreError:
        raise TheatreError("Give the day as 2026-12-31.")
    starts, ends = _clock(starts), _clock(ends)
    if ends <= starts:
        raise TheatreError("The session must end after it starts, on the same day.")
    if surgeon_id is not None and (not _id(surgeon_id) or not db.execute(
            "SELECT 1 FROM providers WHERE id = ? AND clinic_id = ? AND active = 1", (surgeon_id, cid)).fetchone()):
        raise TheatreError("Pick a surgeon from this clinic, or leave it for a shared list.")
    if not _id(weeks) or not 1 <= weeks <= MAX_WEEKS:
        raise TheatreError("Repeat it for 1 to 12 weeks.")
    days = [(first + timedelta(days=7 * i)).isoformat() for i in range(weeks)]
    for d in days:
        if db.execute("""SELECT 1 FROM theatre_sessions WHERE clinic_id = ? AND theatre_id = ? AND day = ? AND status = 'planned'
                         AND starts < ? AND ends > ?""", (cid, theatre_id, d, ends, starts)).fetchone():
            raise TheatreError("That theatre already has a session at that time on one of those days.")
    _begin(db)
    ids = [db.execute("""INSERT INTO theatre_sessions(clinic_id, theatre_id, day, starts, ends, surgeon_provider_id, created_by) VALUES (?,?,?,?,?,?,?)""",
                      (cid, theatre_id, d, starts, ends, surgeon_id, user["id"])).lastrowid for d in days]
    audit.log(db, cid, user["id"], "theatre.session_add", "theatre", theatre_id, f"{len(ids)} sessions")
    return ids


def get(db, cid, sid):
    if not _id(sid):
        return None
    return db.execute("""SELECT s.*, t.name AS theatre, p.name AS surgeon FROM theatre_sessions s JOIN theatres t ON t.id = s.theatre_id
                         LEFT JOIN providers p ON p.id = s.surgeon_provider_id WHERE s.id = ? AND s.clinic_id = ?""", (sid, cid)).fetchone()


def cancel(db, clinic, user, sid, reason):
    cid = clinic["id"]
    _manager(user)
    row = get(db, cid, sid)
    if not row:
        raise TheatreError("That session was not found.")
    if row["status"] != "planned":
        raise TheatreError("That session is already cancelled.")
    if reason not in CANCEL_REASONS:
        raise TheatreError("Pick why the session is cancelled, from the list.")
    _begin(db)
    db.execute("""UPDATE theatre_sessions SET status = 'cancelled', cancel_reason = ?, cancelled_by = ?, cancelled_at = datetime('now')
                  WHERE id = ? AND clinic_id = ?""", (reason, user["id"], sid, cid))
    audit.log(db, cid, user["id"], "theatre.session_cancel", "theatre", row["theatre_id"], reason)


def _window(row):
    return parse_dt(row["day"] + " " + row["starts"]), parse_dt(row["day"] + " " + row["ends"])


def use(db, cid, row):
    """How much of one session was used, from the cases done in its theatre that overlap it."""
    start, end = _window(row)
    planned = _minutes_between(start, end)
    cases = db.execute("""SELECT patient_in_at, patient_out_at FROM theatre_cases WHERE clinic_id = ? AND theatre_id = ? AND status = 'done'
                          AND patient_in_at IS NOT NULL AND patient_out_at IS NOT NULL AND substr(patient_in_at, 1, 10) <= ? AND substr(patient_out_at, 1, 10) >= ?""",
                       (cid, row["theatre_id"], row["day"], row["day"])).fetchall()
    capped = uncapped = 0
    first_in = last_out = None
    n = 0
    for c in cases:
        cin, cout = parse_dt(c["patient_in_at"]), parse_dt(c["patient_out_at"])
        if cout <= start or cin >= end:
            continue
        n += 1
        capped += _minutes_between(max(cin, start), min(cout, end))
        uncapped += _minutes_between(cin, cout)
        first_in = cin if first_in is None or cin < first_in else first_in
        last_out = cout if last_out is None or cout > last_out else last_out
    limit = late_minutes(db, cid)                                          # 0.218: the clinic's own limit
    late = max(0, _minutes_between(start, first_in)) if first_in else None
    early = max(0, _minutes_between(last_out, end)) if last_out else None
    over = max(0, _minutes_between(end, last_out)) if last_out else None
    return {"planned_minutes": planned, "cases": n, "capped_minutes": capped, "uncapped_minutes": uncapped, "capped_pct": _pct(capped, planned),
            "uncapped_pct": _pct(uncapped, planned), "late_start_minutes": late, "early_finish_minutes": early, "overrun_minutes": over,
            "late_start": late is not None and late > limit, "early_finish": early is not None and early > limit,
            "overrun": over is not None and over > 0}


_LIST = """SELECT s.*, t.name AS theatre, p.name AS surgeon FROM theatre_sessions s JOIN theatres t ON t.id = s.theatre_id
           LEFT JOIN providers p ON p.id = s.surgeon_provider_id WHERE s.clinic_id = ? AND s.day BETWEEN ? AND ?
           ORDER BY s.day, lower(t.name), s.starts, s.id"""


def week(db, clinic, date=None, now=None):
    """The sessions of the week (Monday to Sunday) that holds the date, each with its use."""
    cid, now = clinic["id"], _now(clinic, now)
    if date in (None, ""):
        date = now.date().isoformat()
    try:
        chosen = _day(date)
    except TheatreError:
        raise TheatreError("Give the date as 2026-12-31.")
    monday = chosen - timedelta(days=chosen.weekday())
    sunday = monday + timedelta(days=6)
    rows = [dict(r) for r in db.execute(_LIST, (cid, monday.isoformat(), sunday.isoformat()))]
    for r in rows:
        r["use"] = use(db, cid, r) if r["status"] == "planned" else None
    return {"date": date, "monday": monday.isoformat(), "sunday": sunday.isoformat(), "previous": (monday - timedelta(days=7)).isoformat(),
            "next": (monday + timedelta(days=7)).isoformat(), "sessions": rows}


def for_day(db, cid, day):
    return [dict(r) for r in db.execute(_LIST, (cid, day, day)) if r["status"] == "planned"]


def report(db, clinic, start, end):
    """Sessions from the first day to the last, both included: planned and cancelled, and the use of the planned ones."""
    cid = clinic["id"]
    first, last = _day(start), _day(end)
    if first > last:
        raise TheatreError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise TheatreError("Pick a range of one year or less.")
    rows = db.execute(_LIST, (cid, start, end)).fetchall()
    reasons = {k: 0 for k in CANCEL_REASONS}
    out = {"sessions": 0, "cancelled": 0, "planned_minutes": 0, "capped_minutes": 0, "uncapped_minutes": 0, "late_starts": 0,
           "early_finishes": 0, "overruns": 0, "empty": 0}
    for r in rows:
        if r["status"] == "cancelled":
            out["cancelled"] += 1
            reasons[r["cancel_reason"]] += 1
            continue
        out["sessions"] += 1
        u = use(db, cid, r)
        for k in ("planned_minutes", "capped_minutes", "uncapped_minutes"):
            out[k] += u[k]
        out["late_starts"] += u["late_start"]
        out["early_finishes"] += u["early_finish"]
        out["overruns"] += u["overrun"]
        out["empty"] += u["cases"] == 0
    out["capped_pct"] = _pct(out["capped_minutes"], out["planned_minutes"])
    out["uncapped_pct"] = _pct(out["uncapped_minutes"], out["planned_minutes"])
    out["cancel_reasons"] = reasons
    return out
