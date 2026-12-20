"""Food and drink chart for a person at medium nutrition risk, and its review after 3 days (version 0.162).

BAPEN's 'MUST' asks, in hospital, for a person at medium risk: observe, by recording food intake for 3 days; if intake is adequate there is
little concern and screening is repeated weekly; if it is inadequate there is clinical concern, so follow local policy, set goals and improve
overall intake. This adds that record.

Here, on an inpatient stay or day case, a clinician records each meal or snack (which meal, how much of it was eaten, whether a nutritional
supplement was taken) and any drinks in millilitres; an entry put in by mistake is struck out with a reason, never deleted. After a 'MUST' screen
of medium risk (0.159), once 3 days have passed since the screen, a clinician reviews the chart and records whether intake was adequate. The
board shows, for stays going on, people whose latest screen is medium risk and who have no review yet, with the day of the 3 they are on and
whether the review is due, and people whose intake was found inadequate. The chart shows each day's entries, the drinks total and the share of
meals with half or more eaten. Nothing here decides adequacy: the clinician does."""
from datetime import timedelta

from . import audit, permissions, visits as V
from .timeutil import now_local, parse_dt, to_str

MEALS = {"breakfast": "Breakfast", "mid_morning": "Mid-morning", "lunch": "Lunch", "afternoon": "Afternoon", "supper": "Supper",
         "evening": "Evening", "other": "Other"}
PORTIONS = {"none": ("None", 0), "quarter": ("A quarter", 25), "half": ("Half", 50), "three_quarters": ("Three quarters", 75), "all": ("All", 100)}
PORTION_WORDS = {k: v[0] for k, v in PORTIONS.items()}
STRIKE_REASONS = {"wrong_person": "Wrong person", "wrong_value": "Wrong amount", "duplicate": "Entered twice", "other": "Other"}
OUTCOMES = {"adequate": "Intake adequate", "inadequate": "Intake inadequate"}
STAY_TYPES = ("inpatient", "day_case")
CHART_DAYS, MAX_DRINK = 3, 3000
TIME_HELP = "Give the time as 2026-12-31 14:30."


class FoodError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _clinical(user):
    if not permissions.can_clinical(user):
        raise FoodError("Only clinical staff can record food and drink.")


def _time(at, now, floor, too_early):
    if at in (None, ""):
        when = now
    else:
        try:
            when = parse_dt(str(at).strip().replace("T", " ")[:16])
        except ValueError:
            raise FoodError(TIME_HELP)
    if when > now:
        raise FoodError("The time cannot be in the future.")
    if when < parse_dt(floor):
        raise FoodError(too_early)
    return when


def record(db, clinic, user, visit_id, meal=None, portion=None, supplement=False, drink_ml=None, at=None, now=None):
    """Record a meal or snack (meal and portion together), a drink in ml, or both."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    visit = V.get(db, cid, visit_id) if _id(visit_id) else None
    if not visit or visit["visit_type"] not in STAY_TYPES or visit["status"] != "in":
        raise FoodError("Pick an inpatient stay or day case that is going on.")
    if (meal is None) != (portion is None):
        raise FoodError("Give the meal and how much of it was eaten together.")
    if meal is not None and (not isinstance(meal, str) or meal not in MEALS):
        raise FoodError("Pick the meal, from the list.")
    if portion is not None and (not isinstance(portion, str) or portion not in PORTIONS):
        raise FoodError("Pick how much was eaten, from the list.")
    if not isinstance(supplement, bool):
        raise FoodError("Say whether a nutritional supplement was taken.")
    if supplement and meal is None:
        raise FoodError("Record a supplement with the meal or snack it went with.")
    if drink_ml is not None and (not _id(drink_ml) or not 1 <= drink_ml <= MAX_DRINK):
        raise FoodError("Give the drink in whole millilitres, from 1 to 3000.")
    if meal is None and drink_ml is None:
        raise FoodError("Record a meal or snack, a drink, or both.")
    when = _time(at, now, visit["arrived_at"], "The entry cannot be before the stay began.")
    eid = db.execute("""INSERT INTO food_intake(clinic_id, patient_id, visit_id, eaten_at, meal, portion, supplement, drink_ml, recorded_by)
                        VALUES (?,?,?,?,?,?,?,?,?)""", (cid, visit["patient_id"], visit["id"], to_str(when), meal, portion, 1 if supplement else 0,
                                                         drink_ml, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "food.record", "visit", visit["id"], meal or "drink")
    return eid


def strike(db, clinic, user, entry_id, reason, now=None):
    """Strike out an entry put in by mistake. It stays on the chart, crossed out, and stops counting."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    row = db.execute("SELECT * FROM food_intake WHERE id = ? AND clinic_id = ?", (entry_id, cid)).fetchone() if _id(entry_id) else None
    if not row:
        raise FoodError("That entry was not found.")
    if row["struck_reason"]:
        raise FoodError("That entry is already struck out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise FoodError("Pick why the entry is struck out, from the list.")
    db.execute("UPDATE food_intake SET struck_reason = ?, struck_at = ?, struck_by = ? WHERE id = ? AND clinic_id = ?",
               (reason, to_str(max(now, parse_dt(row["eaten_at"]))), user["id"], row["id"], cid))
    audit.log(db, cid, user["id"], "food.strike", "visit", row["visit_id"], reason)


def _medium(db, cid, visit_id):
    """The latest 'MUST' screen of the stay, if it is medium risk."""
    row = db.execute("SELECT * FROM nutrition_screens WHERE clinic_id = ? AND visit_id = ? ORDER BY screened_at DESC, id DESC LIMIT 1",
                     (cid, visit_id)).fetchone()
    return row if row and row["risk"] == "medium" else None


def review(db, clinic, user, screen_id, outcome, at=None, now=None):
    """After 3 days of chart since a medium-risk screen, record whether intake was adequate."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    screen = db.execute("SELECT * FROM nutrition_screens WHERE id = ? AND clinic_id = ?", (screen_id, cid)).fetchone() if _id(screen_id) else None
    if not screen:
        raise FoodError("That screen was not found.")
    if screen["risk"] != "medium":
        raise FoodError("The food chart review follows a medium-risk screen.")
    if db.execute("SELECT 1 FROM food_reviews WHERE clinic_id = ? AND screen_id = ?", (cid, screen["id"])).fetchone():
        raise FoodError("This food chart is already reviewed.")
    if not isinstance(outcome, str) or outcome not in OUTCOMES:
        raise FoodError("Pick whether intake was adequate, from the list.")
    earliest = parse_dt(screen["screened_at"]) + timedelta(days=CHART_DAYS)
    when = _time(at, now, to_str(earliest), "Review the chart once 3 days have passed since the screen.")
    db.execute("""INSERT INTO food_reviews(clinic_id, patient_id, visit_id, screen_id, outcome, reviewed_at, reviewed_by) VALUES (?,?,?,?,?,?,?)""",
               (cid, screen["patient_id"], screen["visit_id"], screen["id"], outcome, to_str(when), user["id"]))
    audit.log(db, cid, user["id"], "food.review", "visit", screen["visit_id"], outcome)


def days(db, cid, visit_id):
    """The chart by day: each day's entries (struck ones kept, marked), the drinks total and the share of meals with half or more eaten."""
    rows = db.execute("SELECT * FROM food_intake WHERE clinic_id = ? AND visit_id = ? ORDER BY eaten_at, id", (cid, visit_id)).fetchall()
    out = {}
    for r in rows:
        day = out.setdefault(r["eaten_at"][:10], {"date": r["eaten_at"][:10], "entries": [], "drink_ml": 0, "meals": 0, "half_or_more": 0})
        day["entries"].append(dict(r, struck=bool(r["struck_reason"])))
        if r["struck_reason"]:
            continue
        day["drink_ml"] += r["drink_ml"] or 0
        if r["meal"]:
            day["meals"] += 1
            day["half_or_more"] += PORTIONS[r["portion"]][1] >= 50
    for day in out.values():
        day["share"] = round(100 * day["half_or_more"] / day["meals"]) if day["meals"] else None
    return [out[k] for k in sorted(out, reverse=True)]


def board(db, clinic, now=None):
    """Stays going on: people on the 3-day chart after a medium-risk screen (the day they are on, and whether the review is due), and people
    whose intake was found inadequate at the latest review."""
    cid, now = clinic["id"], _now(clinic, now)
    rows = db.execute("""SELECT v.*, p.first_name, p.last_name FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                         WHERE v.clinic_id = ? AND v.status = 'in' AND v.visit_type IN ('inpatient','day_case') ORDER BY v.arrived_at, v.id""",
                      (cid,)).fetchall()
    out = {"charting": [], "inadequate": []}
    for v in rows:
        screen = _medium(db, cid, v["id"])
        if screen and not db.execute("SELECT 1 FROM food_reviews WHERE clinic_id = ? AND screen_id = ?", (cid, screen["id"])).fetchone():
            elapsed = now - parse_dt(screen["screened_at"])
            out["charting"].append(dict(v, screen_id=screen["id"], day=min(CHART_DAYS, elapsed.days + 1), due=elapsed >= timedelta(days=CHART_DAYS)))
        last = db.execute("SELECT outcome FROM food_reviews WHERE clinic_id = ? AND visit_id = ? ORDER BY reviewed_at DESC, id DESC LIMIT 1",
                          (cid, v["id"])).fetchone()
        if last and last["outcome"] == "inadequate":
            out["inadequate"].append(dict(v))
    return out


def for_visit(db, cid, visit_id):
    screen = _medium(db, cid, visit_id)
    reviews = db.execute("SELECT * FROM food_reviews WHERE clinic_id = ? AND visit_id = ? ORDER BY reviewed_at, id", (cid, visit_id)).fetchall()
    open_screen = screen if screen and not any(r["screen_id"] == screen["id"] for r in reviews) else None
    return {"days": days(db, cid, visit_id), "screen": open_screen, "reviews": reviews}
