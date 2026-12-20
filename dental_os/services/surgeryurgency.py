"""How urgent an operation is (version 0.181).

Since 0.87 a theatre case has a priority (elective, urgent or emergency), which says nothing about how soon the operation must happen. Here a
dentist or a manager records the NCEPOD Classification of Intervention for a booked case, and when the decision to operate was made. The four
categories, their descriptions and their timing are worded exactly as the National Confidential Enquiry into Patient Outcome and Death gives
them (ncepod.org.uk/classification.html): 1 Immediate, "within minutes of decision to operate"; 2 Urgent, "within hours of decision to operate
and normally once resuscitation completed"; 3 Expedited, "within days of decision to operate"; 4 Elective, "planned".

NCEPOD gives no number of minutes, so none is built in. A manager may set the clinic's own target for categories 1 to 3, in minutes; without
one, the board shows how long each person has waited and the report shows the times, with no judgement. The category can be changed until the
person is brought in; the time of the decision stays unless a new one is given. The board lists booked cases in categories 1 to 3 that are
waiting, most urgent first, with the minutes since the decision and a badge when the clinic's target is passed. The report gives, for each
category, the decisions in the range, how many reached theatre, were cancelled or still wait, the median minutes from decision to the person
being brought in, and the share within the target.

The rows follow the case (privacy.CHILD). The audit trail says what happened and the category codes, never anything typed."""
from statistics import median

from . import audit, permissions
from .billing import _begin
from .theatre import MAX_DAYS, TheatreError, _day, _minutes_between, _now, _time
from .timeutil import parse_dt, to_str

# code, description, timing, name. Words from ncepod.org.uk/classification.html.
CATEGORIES = {
    "immediate": ("1", "Immediate (A) lifesaving or (B) limb or organ-saving intervention. Resuscitation simultaneous with surgical treatment.",
                  "Within minutes of decision to operate", "Immediate"),
    "urgent": ("2", "Acute onset or deterioration of conditions that threaten life or organ survival; fixation of fractures; relief of distressing symptoms.",
               "Within hours of decision to operate and normally once resuscitation completed", "Urgent"),
    "expedited": ("3", "Stable patient requiring early intervention for a condition that is not an immediate threat to life, limb or organ survival",
                  "Within days of decision to operate", "Expedited"),
    "elective": ("4", "Surgical procedure planned or booked in advance of routine admission to hospital", "Planned", "Elective"),
}
WORDS = {w: w for k in CATEGORIES for w in CATEGORIES[k][1:]}          # every word above, for the French check
TARGETED = ("immediate", "urgent", "expedited")
MAX_TARGET = 20160                                                     # 14 days, in minutes


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _rank(category):
    return list(CATEGORIES).index(category)


def for_case(db, cid, case_id):
    return db.execute("SELECT * FROM theatre_urgency WHERE clinic_id = ? AND case_id = ?", (cid, case_id)).fetchone()


def set_urgency(db, clinic, user, case_id, category, decided_at=None, now=None):
    """Record or change the NCEPOD category of a booked case and when the decision to operate was made (now when blank on first record)."""
    cid, now = clinic["id"], _now(clinic, now)
    if not permissions.can_sign(user):
        raise TheatreError("Only a dentist or a manager can record how urgent an operation is.")
    case = db.execute("SELECT * FROM theatre_cases WHERE id = ? AND clinic_id = ?", (case_id, cid)).fetchone() if _id(case_id) else None
    if not case:
        raise TheatreError("That case was not found.")
    if case["status"] == "cancelled":
        raise TheatreError("That case is cancelled.")
    if case["status"] != "booked":
        raise TheatreError("The urgency is recorded before the person is brought in.")
    if not isinstance(category, str) or category not in CATEGORIES:
        raise TheatreError("Pick the urgency from the list.")
    when = None if decided_at in (None, "") else _time(decided_at)
    if when and when > now:
        raise TheatreError("The time of the decision cannot be in the future.")
    old = for_case(db, cid, case["id"])
    if old and old["category"] == category and (when is None or to_str(when) == old["decided_at"]):
        raise TheatreError("That urgency is already recorded.")
    _begin(db)
    if old:
        db.execute("UPDATE theatre_urgency SET category = ?, decided_at = ?, updated_by = ?, updated_at = ? WHERE id = ?",
                   (category, to_str(when) if when else old["decided_at"], user["id"], to_str(now), old["id"]))
        detail = category if old["category"] == category else old["category"] + ">" + category
    else:
        db.execute("""INSERT INTO theatre_urgency(clinic_id, case_id, category, decided_at, decided_by, updated_at) VALUES (?,?,?,?,?,?)""",
                   (cid, case["id"], category, to_str(when or now), user["id"], to_str(now)))
        detail = category
    audit.log(db, cid, user["id"], "theatre.urgency", "theatre_case", case["id"], detail)


def targets(db, cid):
    return {r["category"]: r["minutes"] for r in db.execute("SELECT category, minutes FROM theatre_urgency_targets WHERE clinic_id = ? ORDER BY id", (cid,))}


def set_target(db, clinic, user, category, minutes_text, now=None):
    """Set the clinic's own target, in minutes from decision to theatre, for category 1, 2 or 3. Blank removes it."""
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise TheatreError("Only a manager can set the targets.")
    if category not in TARGETED:
        raise TheatreError("Targets are set for immediate, urgent and expedited operations.")
    text = (minutes_text or "").strip() if isinstance(minutes_text, str) or minutes_text is None else None
    if text == "":
        _begin(db)
        db.execute("DELETE FROM theatre_urgency_targets WHERE clinic_id = ? AND category = ?", (cid, category))
    else:
        if text is None or not text.isdigit() or not 1 <= int(text) <= MAX_TARGET:
            raise TheatreError(f"Give the target as whole minutes from 1 to {MAX_TARGET} (14 days).")
        _begin(db)
        db.execute("""INSERT INTO theatre_urgency_targets(clinic_id, category, minutes) VALUES (?,?,?)
                      ON CONFLICT(clinic_id, category) DO UPDATE SET minutes = excluded.minutes""", (cid, category, int(text)))
    audit.log(db, cid, user["id"], "theatre.urgency_target", "clinic", cid, category)


def waiting(db, clinic, now=None):
    """Booked cases in categories 1 to 3, most urgent first, then longest waiting."""
    cid, now = clinic["id"], _now(clinic, now)
    goal = targets(db, cid)
    rows = db.execute("""SELECT c.*, u.category, u.decided_at, p.first_name, p.last_name FROM theatre_urgency u
                         JOIN theatre_cases c ON c.id = u.case_id JOIN patients p ON p.id = c.patient_id
                         WHERE u.clinic_id = ? AND c.status = 'booked' AND u.category IN ('immediate','urgent','expedited')""", (cid,)).fetchall()
    out = []
    for r in rows:
        row = dict(r)
        row["minutes"] = max(0, _minutes_between(parse_dt(r["decided_at"]), now))
        row["target"] = goal.get(r["category"])
        row["over"] = row["target"] is not None and row["minutes"] > row["target"]
        out.append(row)
    return sorted(out, key=lambda r: (_rank(r["category"]), r["decided_at"], r["id"]))


def report(db, clinic, start, end):
    """For decisions to operate made from the first day to the last: for each category, the counts and the time from decision to theatre."""
    cid = clinic["id"]
    first, last = _day(start), _day(end)
    if first > last:
        raise TheatreError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise TheatreError("Pick a range of one year or less.")
    goal = targets(db, cid)
    rows = db.execute("""SELECT u.category, u.decided_at, c.status, c.patient_in_at FROM theatre_urgency u JOIN theatre_cases c ON c.id = u.case_id
                         WHERE u.clinic_id = ? AND substr(u.decided_at, 1, 10) BETWEEN ? AND ?""", (cid, start, end)).fetchall()
    out = []
    for cat in CATEGORIES:
        mine = [r for r in rows if r["category"] == cat]
        times = [max(0, _minutes_between(parse_dt(r["decided_at"]), parse_dt(r["patient_in_at"]))) for r in mine if r["patient_in_at"]]
        target = goal.get(cat)
        within = None if target is None else sum(1 for t in times if t <= target)
        out.append({"category": cat, "decided": len(mine), "in_theatre": len(times),
                    "cancelled": sum(1 for r in mine if r["status"] == "cancelled" and not r["patient_in_at"]),
                    "waiting": sum(1 for r in mine if r["status"] == "booked"),
                    "median_minutes": round(median(times)) if times else None, "target": target, "within": within,
                    "within_pct": None if target is None or not times else round(100 * within / len(times))})
    return out
