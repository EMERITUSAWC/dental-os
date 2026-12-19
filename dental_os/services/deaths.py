"""The death register (version 0.135). A clinician who can sign records a person's death once, as the WHO international form of medical certificate
of cause of death lays it out. The fields and their answers follow WHO's DORIS death certificate exchange format:

- Part 1: the chain of events, from the immediate cause on line a to the underlying cause on the lowest line filled (up to line d), each with the
  time from onset to death. Lines are filled from the top with no gaps. Part 2: other significant conditions that contributed.
- Manner of death: disease, accident, intentional self-harm, assault, legal intervention, war, could not be determined, pending investigation, unknown.
  For an external cause (accident, self-harm, assault, legal intervention, war) the description is needed, with the date and the place it happened
  when known. Other manners take none of them.
- Surgery in the last four weeks (no, yes, unknown), with the date and reason when yes. Autopsy requested (no, yes, unknown) and, when yes, whether
  its findings were used in the certificate.
- For a woman: was she pregnant, and when (at the time of death, within 42 days before, 43 days to one year before, a year or more before, unknown),
  and did the pregnancy contribute. The question is required for women aged 10 to 54 (or with no date of birth) here; this clinic choice is ours,
  not WHO's. When the record shows a pregnancy going on or a delivery in the 42 days before the death, the answer "no" is refused.
- For a baby who died before age one: multiple pregnancy, birth weight, completed weeks of pregnancy and the mother's age, each when known.

A possible maternal death (pregnant at death or within 42 days, the pregnancy not marked as unrelated, and not an external cause) and a late
maternal death (43 days to a year) are marked for the maternal and perinatal death review; so is a death in the first 28 days of life. The marks
are prompts for review, not a coded cause.
Audit entries say what happened and the manner, never a cause or other words typed."""
from datetime import date, timedelta

from . import audit, permissions, patients as P
from .maternity import STRIKE_REASONS, current
from .postnatal import CARE_DAYS
from .timeutil import now_local, parse_date, parse_dt, to_str

PLACES = {"here": "At this facility", "other_facility": "At another health facility", "home": "At home", "other": "Somewhere else"}
MANNERS = {"disease": "Disease", "accident": "Accident", "self_harm": "Intentional self-harm", "assault": "Assault", "legal_intervention": "Legal intervention",
           "war": "War", "undetermined": "Could not be determined", "pending": "Pending investigation", "unknown": "Unknown"}
EXTERNAL = ("accident", "self_harm", "assault", "legal_intervention", "war")
EXTERNAL_PLACES = {"home": "At home", "residential": "Residential institution", "school": "School, other institution or public administration area",
                   "sports": "Sports and athletics area", "street": "Street and highway", "trade": "Trade and service area",
                   "industrial": "Industrial and construction area", "farm": "Farm", "other": "Other place", "unknown": "Unknown"}
YES_NO = {"no": "No", "yes": "Yes", "unknown": "Unknown"}
TIMINGS = {"at_death": "At the time of death", "within_42_days": "Within 42 days before the death", "43_days_to_1_year": "43 days to one year before the death",
           "over_1_year": "One year or more before the death", "unknown": "Unknown"}
MARKS = {"maternal": "Possible maternal death: for review", "late_maternal": "Possible late maternal death: for review",
         "neonatal": "Death in the first 28 days of life: for review"}
LINES = ("a", "b", "c", "d")
TIME_HELP = "Give the time of death as 2026-12-31 14:30."
CAUSE_MAX, INTERVAL_MAX, OTHER_MAX = 200, 40, 300


class DeathError(Exception):
    pass


def _is_id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _text(value, limit, message):
    value = value.strip() if isinstance(value, str) else ""
    if len(value) > limit:
        raise DeathError(message)
    return value


def _code(value, table, message):
    if not isinstance(value, str) or value not in table:
        raise DeathError(message)
    return value


def _optional(value, table, message):
    return "" if value in (None, "") else _code(value, table, message)


def _day(text, message):
    if text in (None, ""):
        return None
    try:
        day = date.fromisoformat(text) if isinstance(text, str) else None
    except ValueError:
        day = None
    if day is None or day.isoformat() != text:
        raise DeathError(message)
    return day


def _number(value, low, high, message):
    if value in (None, ""):
        return None
    if not _is_id(value) or not low <= value <= high:
        raise DeathError(message)
    return value


def age_days(person, died_on):
    try:
        born = parse_date(person["dob"])
    except (TypeError, ValueError):
        return None
    return (died_on - born).days


def _years(person, died_on):
    try:
        born = parse_date(person["dob"])
    except (TypeError, ValueError):
        return None
    return died_on.year - born.year - ((died_on.month, died_on.day) < (born.month, born.day))


def asks_pregnancy(person, died_on):
    """Whether the form must say if the woman was pregnant: a woman aged 10 to 54, or with no date of birth."""
    if person["gender"] != "Female":
        return False
    years = _years(person, died_on)
    return years is None or 10 <= years <= 54


def _recent_pregnancy(db, cid, pid, died_on):
    """True when the record shows a pregnancy going on, or a delivery in the 42 days before the death."""
    if current(db, cid, pid):
        return True
    d = db.execute("SELECT delivered_at FROM deliveries WHERE clinic_id = ? AND patient_id = ? ORDER BY delivered_at DESC, id DESC LIMIT 1", (cid, pid)).fetchone()
    return bool(d) and 0 <= (died_on - date.fromisoformat(d["delivered_at"][:10])).days <= CARE_DAYS


def record(db, clinic, user, pid, died_at, place, causes, manner, surgery, autopsy, intervals=None, other_conditions="", external=None, surgery_on=None,
           surgery_reason="", autopsy_used="", was_pregnant="", pregnancy_timing="", pregnancy_contributed="", infant=None, now=None):
    """Record a death. `causes` and `intervals` are lists for lines a to d; `external` is {"on", "how", "place"}; `infant` is {"multiple",
    "weight_g", "weeks", "mother_age"}. Returns its id. Nothing is stored when it is refused."""
    cid = clinic["id"]
    now = now or now_local(clinic["timezone"])
    if not permissions.can_sign(user):
        raise DeathError("Only a dentist or a manager can certify a death.")
    person = P.get(db, cid, pid) if _is_id(pid) else None
    if not person:
        raise DeathError("That person was not found.")
    if person["anonymised_on"]:
        raise DeathError("That person has been anonymised.")
    if db.execute("SELECT 1 FROM deaths WHERE clinic_id = ? AND patient_id = ? AND void_reason = ''", (cid, pid)).fetchone():
        raise DeathError("A death is already recorded for this person. Strike it out first if it is wrong.")
    text = died_at.strip().replace("T", " ") if isinstance(died_at, str) else ""
    try:
        when = parse_dt(text)
    except ValueError:
        raise DeathError(TIME_HELP)
    if to_str(when) != text:
        raise DeathError(TIME_HELP)
    if when > now:
        raise DeathError("The time of death cannot be in the future.")
    died_on = when.date()
    days = age_days(person, died_on)
    if days is not None and days < 0:
        raise DeathError("The time of death cannot be before the date of birth.")
    place = _code(place, PLACES, "Pick where the death happened, from the list.")
    causes = list(causes or []) + [""] * 4
    intervals = list(intervals or []) + [""] * 4
    lines = [_text(c, CAUSE_MAX, "Keep each cause to 200 characters or fewer.") for c in causes[:4]]
    gaps = [_text(i, INTERVAL_MAX, "Keep each time from onset to 40 characters or fewer.") for i in intervals[:4]]
    if any(c for c in causes[4:]) or any(i for i in intervals[4:]):
        raise DeathError("Part 1 has four lines, a to d.")
    if not lines[0]:
        raise DeathError("Give the immediate cause of death on line a.")
    for n in range(1, 4):
        if lines[n] and not lines[n - 1]:
            raise DeathError("Fill the lines of Part 1 from the top, with no empty line between causes.")
    for n in range(4):
        if gaps[n] and not lines[n]:
            raise DeathError("Give a time from onset only on a line with a cause.")
    other = _text(other_conditions, OTHER_MAX, "Keep the other conditions to 300 characters or fewer.")
    manner = _code(manner, MANNERS, "Pick the manner of death, from the list.")
    external = external or {}
    if not isinstance(external, dict):
        raise DeathError("Describe the external cause.")
    ext_on = _day(external.get("on"), "Give the date of the injury as 2026-12-31.")
    ext_how = _text(external.get("how"), OTHER_MAX, "Keep the description of the external cause to 300 characters or fewer.")
    ext_place = _optional(external.get("place"), EXTERNAL_PLACES, "Pick where the injury happened, from the list.")
    if manner in EXTERNAL:
        if not ext_how:
            raise DeathError("Describe how the external cause happened.")
        if ext_on and ext_on > died_on:
            raise DeathError("The date of the injury cannot be after the death.")
    elif ext_on or ext_how or ext_place:
        raise DeathError("The external cause is only for an accident, self-harm, assault, legal intervention or war.")
    surgery = _code(surgery, YES_NO, "Say whether there was surgery in the four weeks before the death.")
    s_on = _day(surgery_on, "Give the date of the surgery as 2026-12-31.")
    s_reason = _text(surgery_reason, CAUSE_MAX, "Keep the reason for the surgery to 200 characters or fewer.")
    if surgery == "yes":
        if not s_reason:
            raise DeathError("Give the reason for the surgery.")
        if s_on and not (died_on - timedelta(days=28) <= s_on <= died_on):
            raise DeathError("The surgery must be in the four weeks before the death.")
    elif s_on or s_reason:
        raise DeathError("Give the surgery date and reason only when there was surgery.")
    autopsy = _code(autopsy, YES_NO, "Say whether an autopsy was requested.")
    used = _optional(autopsy_used, YES_NO, "Say whether the autopsy findings were used, from the list.")
    if autopsy == "yes" and not used:
        raise DeathError("Say whether the autopsy findings were used in the certificate.")
    if autopsy != "yes" and used:
        raise DeathError("Answer about the autopsy findings only when an autopsy was requested.")
    pregnant = _optional(was_pregnant, YES_NO, "Say whether she was pregnant, from the list.")
    timing = _optional(pregnancy_timing, TIMINGS, "Pick when she was pregnant, from the list.")
    contributed = _optional(pregnancy_contributed, YES_NO, "Say whether the pregnancy contributed to the death, from the list.")
    if person["gender"] != "Female" and (pregnant or timing or contributed):
        raise DeathError("The pregnancy questions are for women.")
    if asks_pregnancy(person, died_on) and not pregnant:
        raise DeathError("Say whether she was pregnant, or had been in the year before the death.")
    if pregnant == "no" and _recent_pregnancy(db, cid, pid, died_on):
        raise DeathError("The record shows a pregnancy going on or a birth in the 42 days before the death. Check the pregnancy answer.")
    if pregnant == "yes" and not timing:
        raise DeathError("Say when she was pregnant.")
    if pregnant != "yes" and (timing or contributed):
        raise DeathError("Answer when she was pregnant only when she was.")
    infant = infant or {}
    if not isinstance(infant, dict):
        raise DeathError("Give the details for the baby.")
    multiple = _optional(infant.get("multiple"), YES_NO, "Say whether it was a multiple pregnancy, from the list.")
    weight = _number(infant.get("weight_g"), 200, 7000, "Give the birth weight in grams, from 200 to 7000.")
    weeks = _number(infant.get("weeks"), 20, 45, "Give the completed weeks of pregnancy, from 20 to 45.")
    mother = _number(infant.get("mother_age"), 10, 70, "Give the mother's age in years, from 10 to 70.")
    if (multiple or weight or weeks or mother) and (days is None or days >= 365):
        raise DeathError("The details for a baby are for a death before age one.")
    did = db.execute("""INSERT INTO deaths(clinic_id, patient_id, died_at, place, cause_a, interval_a, cause_b, interval_b, cause_c, interval_c, cause_d,
                        interval_d, other_conditions, manner, external_on, external_how, external_place, surgery, surgery_on, surgery_reason, autopsy,
                        autopsy_used, was_pregnant, pregnancy_timing, pregnancy_contributed, multiple_birth, birth_weight_g, birth_weeks, mother_age,
                        age_days, certified_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, pid, to_str(when), place, lines[0], gaps[0], lines[1], gaps[1], lines[2], gaps[2], lines[3], gaps[3], other, manner,
                      ext_on.isoformat() if ext_on else None, ext_how, ext_place, surgery, s_on.isoformat() if s_on else None, s_reason, autopsy, used,
                      pregnant, timing, contributed, multiple, weight, weeks, mother, days, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "death.record", "death", did, manner)
    return did


def died(db, cid, pid):
    """The standing death record of a person, or None. Messages are never sent to a person who has died (0.138)."""
    return db.execute("SELECT * FROM deaths WHERE clinic_id = ? AND patient_id = ? AND void_reason = ''", (cid, pid)).fetchone()


DIED_MESSAGE = "This person has died. No message is sent."
OPEN_VISITS = ("planned", "unscheduled", "asap", "scheduled")


def open_visits(db, cid, pid, now):
    """Visits still to come for the person: booked from now on, or on the waiting list."""
    marks = ",".join("?" * len(OPEN_VISITS))
    return db.execute(f"""SELECT * FROM appointments WHERE clinic_id = ? AND patient_id = ? AND status IN ({marks})
                          AND (start_at IS NULL OR start_at >= ?) ORDER BY start_at IS NULL, start_at, id""", (cid, pid, *OPEN_VISITS, to_str(now))).fetchall()


def close_after_death(db, clinic, user, pid, now=None):
    """After a death is recorded: cancel the visits still to come, switch off check-up recalls and skip messages waiting to go. Returns the counts.
    It is a step of its own, so that a death recorded for the wrong person changes nothing else until someone checks it."""
    cid = clinic["id"]
    now = (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)
    if not permissions.can_sign(user):
        raise DeathError("Only a dentist or a manager can close the record after a death.")
    if not _is_id(pid) or not died(db, cid, pid):
        raise DeathError("No death is recorded for this person.")
    visits = open_visits(db, cid, pid, now)
    for a in visits:
        db.execute("""UPDATE appointments SET status = 'broken', break_reason = 'cancelled', updated_at = datetime('now')
                      WHERE id = ? AND clinic_id = ?""", (a["id"], cid))
    recalls_off = db.execute("UPDATE recalls SET status = 'disabled' WHERE clinic_id = ? AND patient_id = ? AND status != 'disabled'", (cid, pid)).rowcount
    skipped = db.execute("""UPDATE outbox SET status = 'skipped', skip_reason = 'The person has died', done_at = datetime('now'), done_by = ?
                            WHERE clinic_id = ? AND patient_id = ? AND status = 'queued'""", (user["id"], cid, pid)).rowcount
    audit.log(db, cid, user["id"], "death.close", "patient", pid, f"{len(visits)} visits, {recalls_off} recalls, {skipped} messages")
    return {"visits": len(visits), "recalls": recalls_off, "messages": skipped}


def strike(db, clinic, user, death_id, reason, now=None):
    cid = clinic["id"]
    now = now or now_local(clinic["timezone"])
    if not permissions.can_sign(user):
        raise DeathError("Only a dentist or a manager can strike out a death record.")
    row = db.execute("SELECT * FROM deaths WHERE id = ? AND clinic_id = ?", (death_id, cid)).fetchone() if _is_id(death_id) else None
    if not row or row["void_reason"]:
        raise DeathError("That death record was not found.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise DeathError("Pick why it is struck out, from the list.")
    db.execute("UPDATE deaths SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ?",
               (reason, now.date().isoformat(), user["id"], death_id, cid))
    audit.log(db, cid, user["id"], "death.strike", "death", death_id, reason)


def marks_of(row):
    marks = []
    if row["was_pregnant"] == "yes" and row["pregnancy_contributed"] != "no" and row["manner"] not in EXTERNAL:
        if row["pregnancy_timing"] in ("at_death", "within_42_days"):
            marks.append("maternal")
        elif row["pregnancy_timing"] == "43_days_to_1_year":
            marks.append("late_maternal")
    if row["age_days"] is not None and row["age_days"] < 28:
        marks.append("neonatal")
    return marks


def _show(row):
    r = dict(row)
    r["lines"] = [{"line": k, "cause": r["cause_" + k], "interval": r["interval_" + k]} for k in LINES if r["cause_" + k]]
    r["underlying"] = r["lines"][-1]["cause"]
    r["marks"] = marks_of(r)
    return r


def for_patient(db, clinic, pid):
    """The person's death records, the standing one first, with Part 1 as lines and the review marks."""
    rows = [_show(r) for r in db.execute("SELECT * FROM deaths WHERE clinic_id = ? AND patient_id = ? ORDER BY (void_reason = '') DESC, id DESC",
                                         (clinic["id"], pid))]
    standing = [r for r in rows if not r["void_reason"]]
    return {"rows": rows, "standing": standing[0] if standing else None}


def report(db, clinic, start, end):
    """Deaths with a time of death between two dates (at most two years apart): counts by manner and place, the marks for review, under-fives, and the
    underlying causes as written (grouped without regard to case or spaces), most frequent first."""
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise DeathError("Give both dates as 2026-12-31.")
    if last < first:
        raise DeathError("The end date must not be before the start date.")
    if (last - first).days > 731:
        raise DeathError("Pick at most two years.")
    rows = [_show(r) for r in db.execute("""SELECT d.*, p.first_name, p.last_name FROM deaths d JOIN patients p ON p.id = d.patient_id AND p.clinic_id = d.clinic_id
                                            WHERE d.clinic_id = ? AND d.void_reason = '' AND d.died_at >= ? AND d.died_at < ? ORDER BY d.died_at, d.id""",
                                         (clinic["id"], first.isoformat(), (last + timedelta(days=1)).isoformat()))]
    manners = {k: 0 for k in MANNERS}
    places = {k: 0 for k in PLACES}
    marks = {k: 0 for k in MARKS}
    causes = {}
    for r in rows:
        manners[r["manner"]] += 1
        places[r["place"]] += 1
        for m in r["marks"]:
            marks[m] += 1
        key = " ".join(r["underlying"].lower().split())
        causes.setdefault(key, {"cause": r["underlying"], "count": 0})["count"] += 1
    under_five = sum(1 for r in rows if r["age_days"] is not None and _years_from_days(r) < 5)
    return {"rows": rows, "total": len(rows), "manners": manners, "places": places, "marks": marks, "under_five": under_five,
            "causes": sorted(causes.values(), key=lambda c: (-c["count"], c["cause"].lower()))[:10],
            "review": [r for r in rows if r["marks"]]}


def _years_from_days(r):
    """Whole years of age at death, from the date of death and the stored age in days."""
    died_on = parse_dt(r["died_at"]).date()
    born = died_on - timedelta(days=r["age_days"])
    return died_on.year - born.year - ((died_on.month, died_on.day) < (born.month, born.day))
