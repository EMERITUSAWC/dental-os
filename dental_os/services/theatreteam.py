"""The theatre team for a case (version 0.179).

Since 0.87 a case names its surgeon and, if any, its anaesthetist. The rest of the team in the room were not recorded, though the WHO Surgical
Safety Checklist's time out asks that "all team members introduced by name and role" (0.176), and the surgical counts (0.174) are done by two of
them. Here clinical staff record who else was in the team for a case and in which role: scrub practitioner, circulating practitioner,
anaesthetic practitioner, surgical assistant, recovery practitioner, or a student or observer, from when, and when each left.

A person is on a case once. While they have not left, they cannot also be on another case that is in a theatre at the same time. Nobody can
leave before they joined. No minimum team is enforced: what a team needs differs by country and by operation, so the page shows who was there
and the report counts cases and minutes for each person. The team rows hold staff, not patient data; they follow the case (privacy.CHILD).
The audit trail says what happened and the role, never anything typed."""
from . import audit, permissions
from .billing import _begin
from .theatre import IN_THEATRE, MAX_DAYS, TheatreError, _day, _minutes_between, _now, _time
from .timeutil import parse_dt, to_str

ROLES = {"scrub": "Scrub practitioner", "circulating": "Circulating practitioner", "anaesthetic": "Anaesthetic practitioner",
         "assistant": "Surgical assistant", "recovery": "Recovery practitioner", "observer": "Student or observer"}


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _case(db, cid, case_id):
    row = db.execute("SELECT * FROM theatre_cases WHERE id = ? AND clinic_id = ?", (case_id, cid)).fetchone() if _id(case_id) else None
    if not row:
        raise TheatreError("That case was not found.")
    return row


def _when(at, now):
    return now if at in (None, "") else _time(at)


def add(db, clinic, user, case_id, staff_id, role, at=None, now=None):
    """Put a member of staff on a case's team in a role, from the time given (now when blank). Returns the row's id."""
    cid, now = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise TheatreError("Only clinical staff can record the theatre team.")
    case = _case(db, cid, case_id)
    if case["status"] not in IN_THEATRE:
        raise TheatreError("The team is recorded while the person is in theatre.")
    if role not in ROLES:
        raise TheatreError("Pick the role from the list.")
    staff = db.execute("SELECT * FROM users WHERE id = ? AND clinic_id = ? AND active = 1", (staff_id, cid)).fetchone() if _id(staff_id) else None
    if not staff or not permissions.can_clinical(staff):
        raise TheatreError("Pick a member of the clinical staff.")
    when = _when(at, now)
    if case["patient_in_at"] and when < parse_dt(case["patient_in_at"]):
        raise TheatreError("A team member cannot join before the person was brought in.")
    if when > now:
        raise TheatreError("The time cannot be in the future.")
    if db.execute("SELECT 1 FROM theatre_team WHERE clinic_id = ? AND case_id = ? AND user_id = ?", (cid, case["id"], staff["id"])).fetchone():
        raise TheatreError("That person is already on this case's team.")
    if db.execute(f"""SELECT 1 FROM theatre_team m JOIN theatre_cases c ON c.id = m.case_id WHERE m.clinic_id = ? AND m.user_id = ? AND m.left_at IS NULL
                      AND c.status IN ({",".join("'" + s + "'" for s in IN_THEATRE)}) AND c.id != ?""", (cid, staff["id"], case["id"])).fetchone():
        raise TheatreError("That person is still on another case in theatre. Record that they left it first.")
    _begin(db)
    mid = db.execute("""INSERT INTO theatre_team(clinic_id, case_id, user_id, role, joined_at, recorded_by) VALUES (?,?,?,?,?,?)""",
                     (cid, case["id"], staff["id"], role, to_str(when), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "theatre.team_add", "theatre_case", case["id"], role)
    return mid


def leave(db, clinic, user, member_id, at=None, now=None):
    """Record that a team member left the case."""
    cid, now = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise TheatreError("Only clinical staff can record the theatre team.")
    row = db.execute("SELECT * FROM theatre_team WHERE id = ? AND clinic_id = ?", (member_id, cid)).fetchone() if _id(member_id) else None
    if not row:
        raise TheatreError("That team member was not found.")
    if row["left_at"]:
        raise TheatreError("That team member has already left.")
    when = _when(at, now)
    if when < parse_dt(row["joined_at"]):
        raise TheatreError("A team member cannot leave before they joined.")
    if when > now:
        raise TheatreError("The time cannot be in the future.")
    _begin(db)
    db.execute("UPDATE theatre_team SET left_at = ?, left_recorded_by = ? WHERE id = ?", (to_str(when), user["id"], row["id"]))
    audit.log(db, cid, user["id"], "theatre.team_leave", "theatre_case", row["case_id"], row["role"])


def for_case(db, cid, case_id):
    return db.execute("""SELECT m.*, u.display_name FROM theatre_team m JOIN users u ON u.id = m.user_id
                         WHERE m.clinic_id = ? AND m.case_id = ? ORDER BY m.joined_at, m.id""", (cid, case_id)).fetchall()


def report(db, clinic, start, end):
    """For cases whose person was brought in from the first day to the last: for each member of staff, the cases and minutes, by role.
    A member still on a case is counted to the time the person left the theatre, or not at all while the case goes on."""
    cid = clinic["id"]
    first, last = _day(start), _day(end)
    if first > last:
        raise TheatreError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise TheatreError("Pick a range of one year or less.")
    rows = db.execute("""SELECT m.user_id, u.display_name, m.role, m.joined_at, m.left_at, c.patient_out_at FROM theatre_team m
                         JOIN theatre_cases c ON c.id = m.case_id JOIN users u ON u.id = m.user_id
                         WHERE m.clinic_id = ? AND substr(c.patient_in_at, 1, 10) BETWEEN ? AND ?""", (cid, start, end)).fetchall()
    people = {}
    for r in rows:
        p = people.setdefault(r["user_id"], {"name": r["display_name"], "cases": 0, "minutes": 0, "roles": {k: 0 for k in ROLES}})
        p["cases"] += 1
        p["roles"][r["role"]] += 1
        end_at = r["left_at"] or r["patient_out_at"]
        if end_at:
            p["minutes"] += max(0, _minutes_between(parse_dt(r["joined_at"]), parse_dt(end_at)))
    return sorted(people.values(), key=lambda p: p["name"].lower())
