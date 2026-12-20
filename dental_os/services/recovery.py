"""The recovery room after an operation (version 0.186).

After the person leaves the theatre (0.87), a clinician records their arrival in recovery (the post-anaesthesia care unit, PACU), scores
them on the Aldrete scoring system as often as needed, and records where they went and when. The five criteria and their wording are as in
StatPearls' "Aldrete Scoring System" (Table 1, updated 2023), with oxygen saturation in place of colour, as Aldrete changed it in 1995: activity,
respiration, circulation, consciousness and oxygenation, each 0, 1 or 2. StatPearls says: "A score of 8 or higher indicates that a patient is
suitable for discharge from the PACU." So a discharge to a ward, a day unit or home needs the latest score to be 8 or more and taken at or
before the discharge. A person who goes to intensive care or back to theatre can go at any score, because that is a move to more care, not a
discharge for being well enough.

One stay per case. The scores and the stay are the person's record (privacy.DIRECT and CHILD). The audit trail says what happened and the
total, never anything typed."""
from statistics import median

from . import audit, permissions
from .billing import _begin
from .theatre import MAX_DAYS, TheatreError, _day, _minutes_between, _now, _time
from .timeutil import parse_dt, to_str

CRITERIA = (
    ("activity", "Activity", ("Unable to move extremities voluntarily or on command", "Able to move two extremities voluntarily or on command",
                              "Able to move all extremities voluntarily or on command")),
    ("respiration", "Respiration", ("Apneic or on the mechanical ventilator", "Dyspnea or limited breathing", "Able to breathe deeply and cough freely")),
    ("circulation", "Circulation", ("Blood pressure +/- 50% or more of the preanesthetic level", "Blood pressure +/- 20% to 49% of the preanesthetic level",
                                    "Blood pressure +/- 20% or less of the preanesthetic level")),
    ("consciousness", "Consciousness", ("Not responding", "Arousable on calling", "Fully awake")),
    ("oxygenation", "Oxygenation", ("O2 saturation <90% even with supplemental oxygen", "Needs supplemental O2 to maintain O2 saturation >90%",
                                    "Able to maintain O2 saturation >92% on room air")),
)
DISCHARGE_SCORE = 8
WORDS = {text: text for _k, label, words in CRITERIA for text in (label,) + words}      # every label and description, for the French check
DESTINATIONS = {"ward": "Ward", "day_unit": "Day surgery unit", "home": "Home", "icu": "Intensive care", "theatre": "Back to theatre", "other": "Other place"}
MORE_CARE = ("icu", "theatre")


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _clinical(user):
    if not permissions.can_clinical(user):
        raise TheatreError("Only clinical staff can record the recovery room.")


def _when(at, now, floor, too_early):
    when = now if at in (None, "") else _time(at)
    if when > now:
        raise TheatreError("The time cannot be in the future.")
    if when < floor:
        raise TheatreError(too_early)
    return when


def get(db, cid, stay_id):
    if not _id(stay_id):
        return None
    return db.execute("""SELECT r.*, c.procedure_name, c.patient_out_at, p.first_name, p.last_name FROM recovery_stays r
                         JOIN theatre_cases c ON c.id = r.case_id JOIN patients p ON p.id = r.patient_id AND p.clinic_id = r.clinic_id
                         WHERE r.id = ? AND r.clinic_id = ?""", (stay_id, cid)).fetchone()


def for_case(db, cid, case_id):
    row = db.execute("SELECT id FROM recovery_stays WHERE clinic_id = ? AND case_id = ?", (cid, case_id)).fetchone()
    return get(db, cid, row["id"]) if row else None


def arrive(db, clinic, user, case_id, at=None, now=None):
    """The person arrives in recovery after leaving the theatre. Returns the stay's id."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    case = db.execute("SELECT * FROM theatre_cases WHERE id = ? AND clinic_id = ?", (case_id, cid)).fetchone() if _id(case_id) else None
    if not case:
        raise TheatreError("That case was not found.")
    if case["status"] != "done" or not case["patient_out_at"]:
        raise TheatreError("The person comes to recovery after leaving the theatre.")
    if db.execute("SELECT 1 FROM recovery_stays WHERE clinic_id = ? AND case_id = ?", (cid, case["id"])).fetchone():
        raise TheatreError("This case already has a recovery stay.")
    when = _when(at, now, parse_dt(case["patient_out_at"]), "The arrival cannot be before the person left the theatre.")
    _begin(db)
    sid = db.execute("INSERT INTO recovery_stays(clinic_id, case_id, patient_id, arrived_at, arrived_by) VALUES (?,?,?,?,?)",
                     (cid, case["id"], case["patient_id"], to_str(when), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "recovery.arrive", "theatre_case", case["id"])
    return sid


def _stay(db, cid, stay_id):
    row = get(db, cid, stay_id)
    if not row:
        raise TheatreError("That recovery stay was not found.")
    return row


def score(db, clinic, user, stay_id, values, at=None, now=None):
    """Score the person on the five criteria (0, 1 or 2 each). Returns the score's id."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    stay = _stay(db, cid, stay_id)
    if stay["discharged_at"]:
        raise TheatreError("The person has left recovery.")
    values = values if isinstance(values, dict) else {}
    clean = {}
    for key, _label, _words in CRITERIA:
        v = values.get(key)
        if not _id(v) or v not in (0, 1, 2):
            raise TheatreError("Score each of the five criteria 0, 1 or 2.")
        clean[key] = v
    when = _when(at, now, parse_dt(stay["arrived_at"]), "A score cannot be before the person arrived in recovery.")
    total = sum(clean.values())
    _begin(db)
    sc = db.execute("""INSERT INTO recovery_scores(clinic_id, stay_id, scored_at, activity, respiration, circulation, consciousness, oxygenation, total,
                       scored_by) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (cid, stay["id"], to_str(when), clean["activity"], clean["respiration"], clean["circulation"], clean["consciousness"],
                     clean["oxygenation"], total, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "recovery.score", "theatre_case", stay["case_id"], str(total))
    return sc


def scores(db, cid, stay_id):
    return db.execute("""SELECT s.*, u.display_name FROM recovery_scores s JOIN users u ON u.id = s.scored_by WHERE s.clinic_id = ? AND s.stay_id = ?
                         ORDER BY s.scored_at, s.id""", (cid, stay_id)).fetchall()


def latest(db, cid, stay_id, at=None):
    """The latest score taken at or before `at` (a time), or the latest of all."""
    rows = scores(db, cid, stay_id)
    if at is not None:
        rows = [r for r in rows if parse_dt(r["scored_at"]) <= at]
    return rows[-1] if rows else None


def discharge(db, clinic, user, stay_id, destination, at=None, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    stay = _stay(db, cid, stay_id)
    if stay["discharged_at"]:
        raise TheatreError("The person has already left recovery.")
    if destination not in DESTINATIONS:
        raise TheatreError("Pick where the person is going, from the list.")
    when = _when(at, now, parse_dt(stay["arrived_at"]), "The person cannot leave before they arrived.")
    last = latest(db, cid, stay["id"], when)
    if destination not in MORE_CARE:
        if not last:
            raise TheatreError("Score the person before they leave recovery.")
        if last["total"] < DISCHARGE_SCORE:
            raise TheatreError("The latest score is below 8. A person leaves recovery for a ward, the day unit or home at 8 or more.")
    _begin(db)
    db.execute("UPDATE recovery_stays SET discharged_at = ?, destination = ?, discharged_by = ?, discharge_score = ? WHERE id = ? AND clinic_id = ?",
               (to_str(when), destination, user["id"], last["total"] if last else None, stay["id"], cid))
    audit.log(db, cid, user["id"], "recovery.discharge", "theatre_case", stay["case_id"], destination)


def board(db, clinic, now=None):
    """Everyone in recovery now, longest first, with minutes since arrival and the latest score."""
    cid, now = clinic["id"], _now(clinic, now)
    rows = []
    for r in db.execute("""SELECT r.id FROM recovery_stays r WHERE r.clinic_id = ? AND r.discharged_at IS NULL ORDER BY r.arrived_at, r.id""", (cid,)):
        stay = dict(get(db, cid, r["id"]))
        last = latest(db, cid, stay["id"])
        stay["minutes"] = max(0, _minutes_between(parse_dt(stay["arrived_at"]), now))
        stay["score"] = last["total"] if last else None
        stay["scored_at"] = last["scored_at"] if last else None
        stay["ready"] = bool(last) and last["total"] >= DISCHARGE_SCORE
        rows.append(stay)
    return rows


def report(db, clinic, start, end):
    """Stays that began from the first day to the last: how many, how long, where people went."""
    cid = clinic["id"]
    first, last = _day(start), _day(end)
    if first > last:
        raise TheatreError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise TheatreError("Pick a range of one year or less.")
    rows = db.execute("""SELECT arrived_at, discharged_at, destination FROM recovery_stays WHERE clinic_id = ? AND substr(arrived_at, 1, 10) BETWEEN ? AND ?""",
                      (cid, start, end)).fetchall()
    minutes = [_minutes_between(parse_dt(r["arrived_at"]), parse_dt(r["discharged_at"])) for r in rows if r["discharged_at"]]
    places = {k: 0 for k in DESTINATIONS}
    for r in rows:
        if r["destination"]:
            places[r["destination"]] += 1
    return {"stays": len(rows), "left": len(minutes), "still_in": len(rows) - len(minutes), "median_minutes": median(minutes) if minutes else None,
            "destinations": places}
