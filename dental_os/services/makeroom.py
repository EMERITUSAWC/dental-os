"""Making room for an urgent operation (version 0.182).

0.181 records how urgent an operation is (the NCEPOD Classification of Intervention). When a case in category 1 (Immediate) or 2 (Urgent)
needs a theatre that a less urgent case holds, a dentist or a manager can now move that case to a later time and give its theatre and start
to the urgent case, in one step: either both moves happen or neither does. The urgent case keeps its own length and team. If the slot's start
has already gone, the urgent case starts now.

A case can be moved only for a case that is more urgent than it: an Immediate case can move an Urgent, Expedited or Elective one, an Urgent
case can move an Expedited or Elective one. A case with no urgency recorded counts as Elective. Both cases must still be booked. The usual
booking checks still apply to both moves: no time that has gone, and no clash of theatre, surgeon, anaesthetist or person.

Every move is kept (theatre_bumps): which case, for which case, the old and the new start, the urgent case's category, when and by whom. The
theatre list marks a case that was moved, and the theatre report counts the moves. The rows follow the case (privacy.CHILD). The audit trail
says what happened and the category, never anything typed."""
from . import audit, permissions
from . import theatre as T
from .billing import _begin
from .surgeryurgency import CATEGORIES
from .theatre import MAX_DAYS, TheatreError, _day, _now
from .timeutil import parse_dt, to_str

MOVERS = ("immediate", "urgent")


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _rank(category):
    return list(CATEGORIES).index(category or "elective")


def _case(db, cid, case_id):
    row = db.execute("""SELECT c.*, u.category FROM theatre_cases c LEFT JOIN theatre_urgency u ON u.case_id = c.id
                        WHERE c.id = ? AND c.clinic_id = ?""", (case_id, cid)).fetchone() if _id(case_id) else None
    if not row:
        raise TheatreError("That case was not found.")
    return row


def make_room(db, clinic, user, urgent_id, moved_id, new_start, now=None):
    """Move a less urgent booked case to `new_start` and give its theatre and start to an Immediate or Urgent case."""
    cid, now = clinic["id"], _now(clinic, now)
    if not permissions.can_sign(user):
        raise TheatreError("Only a dentist or a manager can move a case to make room.")
    urgent, moved = _case(db, cid, urgent_id), _case(db, cid, moved_id)
    if urgent["id"] == moved["id"]:
        raise TheatreError("Pick two different cases.")
    if urgent["category"] not in MOVERS:
        raise TheatreError("Only an immediate or urgent case can take another case's slot.")
    if urgent["status"] != "booked" or moved["status"] != "booked":
        raise TheatreError("Both cases must still be booked.")
    if _rank(moved["category"]) <= _rank(urgent["category"]):
        raise TheatreError("A case that is as urgent or more urgent cannot be moved for this one.")
    slot = max(parse_dt(moved["planned_start"]), now.replace(second=0, microsecond=0))
    _begin(db)
    T.reschedule(db, clinic, user, moved["id"], moved["theatre_id"], new_start, moved["planned_minutes"], now=now)
    T.reschedule(db, clinic, user, urgent["id"], moved["theatre_id"], to_str(slot), urgent["planned_minutes"], now=now)
    new = db.execute("SELECT planned_start FROM theatre_cases WHERE id = ?", (moved["id"],)).fetchone()[0]
    db.execute("""INSERT INTO theatre_bumps(clinic_id, case_id, for_case_id, old_start, new_start, category, done_at, done_by)
                  VALUES (?,?,?,?,?,?,?,?)""", (cid, moved["id"], urgent["id"], moved["planned_start"], new, urgent["category"], to_str(now), user["id"]))
    audit.log(db, cid, user["id"], "theatre.make_room", "theatre_case", moved["id"], urgent["category"])


def for_case(db, cid, case_id):
    return db.execute("SELECT * FROM theatre_bumps WHERE clinic_id = ? AND case_id = ? ORDER BY done_at, id", (cid, case_id)).fetchall()


def moved_ids(db, cid, case_ids):
    """Which of these cases were moved to make room at least once."""
    ids = [i for i in case_ids if _id(i)]
    if not ids:
        return set()
    marks = ",".join("?" * len(ids))
    return {r[0] for r in db.execute(f"SELECT DISTINCT case_id FROM theatre_bumps WHERE clinic_id = ? AND case_id IN ({marks})", [cid] + ids)}


def movable(db, clinic, urgent):
    """Booked cases less urgent than this one, from today on, soonest first: the cases it could take the slot of."""
    cid = clinic["id"]
    if urgent["category"] not in MOVERS or urgent["status"] != "booked":
        return []
    rows = db.execute("""SELECT c.*, u.category, t.name AS theatre_name, p.first_name, p.last_name FROM theatre_cases c
                         LEFT JOIN theatre_urgency u ON u.case_id = c.id JOIN theatres t ON t.id = c.theatre_id JOIN patients p ON p.id = c.patient_id
                         WHERE c.clinic_id = ? AND c.status = 'booked' AND c.id != ? AND substr(c.planned_start, 1, 10) >= ?
                         ORDER BY c.planned_start, c.id""", (cid, urgent["id"], to_str(_now(clinic, None))[:10])).fetchall()
    return [r for r in rows if _rank(r["category"]) > _rank(urgent["category"])]


def report(db, clinic, start, end):
    """Moves made to make room from the first day to the last: how many, how many cases and people were moved, by the urgent case's category."""
    cid = clinic["id"]
    first, last = _day(start), _day(end)
    if first > last:
        raise TheatreError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise TheatreError("Pick a range of one year or less.")
    rows = db.execute("""SELECT b.case_id, b.category, c.patient_id FROM theatre_bumps b JOIN theatre_cases c ON c.id = b.case_id
                         WHERE b.clinic_id = ? AND substr(b.done_at, 1, 10) BETWEEN ? AND ?""", (cid, start, end)).fetchall()
    return {"moves": len(rows), "cases": len({r["case_id"] for r in rows}), "people": len({r["patient_id"] for r in rows}),
            "by_category": {k: sum(1 for r in rows if r["category"] == k) for k in MOVERS}}
