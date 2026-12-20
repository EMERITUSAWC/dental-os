"""Delirium screening with the 4AT, and the clinical assessment that follows a positive screen (version 0.160).

NICE guideline CG103 (delirium: prevention, diagnosis and management) asks hospitals to check people at risk of delirium when they are admitted,
including everyone aged 65 or over, and when a change is noticed, and to have a trained healthcare professional carry out a clinical assessment
when there are signs of delirium. The 4AT is a short screen with four items: alertness (normal 0, clearly abnormal 4), the AMT4 (age, date of
birth, place, current year: no mistakes 0, one 1, two or more or untestable 2), months of the year backwards (7 or more 0, fewer or refuses 1,
untestable 2) and an acute change or fluctuating course over the last 2 weeks, still evident in the last 24 hours (no 0, yes 4). A total of 4 or
more suggests possible delirium and needs a prompt clinical assessment; 1 to 3 suggests possible cognitive impairment; 0 makes delirium or
severe cognitive impairment unlikely. When an item cannot be tried because of the person's condition, the reason is recorded.
4AT (c) 2011-2014 Alasdair MacLullich, Tracy Ryan and Helen Cash, CC BY 4.0, www.the4at.com. Adapted: the wording of the items is shortened
here and kept as choices; the published validation of the official 4AT should not be assumed to apply to this form.

Here, on an inpatient stay or day case for a person aged 18 or over, a clinician records each screen. A dentist or a manager records the clinical
assessment after a screen of 4 or more: delirium or not. The board shows, for stays going on, people 65 or over not screened yet, screens of 4 or
more waiting for the assessment, and people with delirium. The report gives, for a range of days, stays started for people 65 or over, the share
screened, the screens by band, the assessments done and the delirium found. The reason written stays with the screen, never in the activity
log, and anonymising a person clears it."""
from . import audit, permissions, visits as V
from .timeutil import now_local, parse_date, parse_dt, to_str

ALERTNESS = {"normal": ("Normal, or mild sleepiness under 10 seconds after waking", 0), "abnormal": ("Clearly abnormal", 4)}
AMT4 = {"none": ("No mistakes", 0), "one": ("One mistake", 1), "two_plus": ("Two or more mistakes", 2), "untestable": ("Untestable", 2)}
MONTHS = {"seven_plus": ("7 months or more correctly", 0), "fewer": ("Starts but fewer than 7, or refuses", 1), "untestable": ("Untestable", 2)}
CHANGE = {"no": ("No", 0), "yes": ("Yes", 4)}
BANDS = {"unlikely": "Delirium unlikely (0)", "impairment": "Possible cognitive impairment (1 to 3)", "delirium": "Possible delirium (4 or more)"}
OUTCOMES = {"delirium": "Delirium", "no_delirium": "Not delirium"}
ITEM_WORDS = {k: label for items in (ALERTNESS, AMT4, MONTHS, CHANGE) for k, (label, _) in items.items()}
STAY_TYPES = ("inpatient", "day_case")
MIN_AGE, BOARD_AGE, MAX_REASON = 18, 65, 80
TIME_HELP = "Give the time as 2026-12-31 14:30."


class DeliriumError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _time(at, now, floor, too_early):
    if at in (None, ""):
        when = now
    else:
        try:
            when = parse_dt(str(at).strip().replace("T", " ")[:16])
        except ValueError:
            raise DeliriumError(TIME_HELP)
    if when > now:
        raise DeliriumError("The time cannot be in the future.")
    if when < parse_dt(floor):
        raise DeliriumError(too_early)
    return when


def _age(dob, on):
    born = parse_date(dob)
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def band(total):
    return "delirium" if total >= 4 else "impairment" if total >= 1 else "unlikely"


def _pick(value, choices, words):
    if not isinstance(value, str) or value not in choices:
        raise DeliriumError(words)
    return value


def screen(db, clinic, user, visit_id, alertness, amt4, months, change, reason="", at=None, now=None):
    """Record a 4AT screen. reason is needed when the AMT4 or the months backwards could not be tried."""
    cid, now = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise DeliriumError("Only clinical staff can record a delirium screen.")
    visit = V.get(db, cid, visit_id) if _id(visit_id) else None
    if not visit or visit["visit_type"] not in STAY_TYPES or visit["status"] != "in":
        raise DeliriumError("Pick an inpatient stay or day case that is going on.")
    person = db.execute("SELECT dob FROM patients WHERE id = ? AND clinic_id = ?", (visit["patient_id"], cid)).fetchone()
    if not person or not person["dob"]:
        raise DeliriumError("Add the date of birth first: this screen is for adults.")
    _pick(alertness, ALERTNESS, "Pick the alertness, from the list.")
    _pick(amt4, AMT4, "Pick the AMT4 result, from the list.")
    _pick(months, MONTHS, "Pick the months backwards result, from the list.")
    _pick(change, CHANGE, "Say whether there is an acute change or fluctuating course.")
    reason = " ".join(reason.split()) if isinstance(reason, str) else ""
    untestable = "untestable" in (amt4, months)
    if untestable and len(reason) < 3:
        raise DeliriumError("Say why the test could not be tried.")
    if not untestable and reason:
        raise DeliriumError("A reason is recorded only when a test could not be tried.")
    if len(reason) > MAX_REASON:
        raise DeliriumError("Keep the reason to 80 characters.")
    last = db.execute("SELECT MAX(screened_at) FROM delirium_screens WHERE clinic_id = ? AND visit_id = ?", (cid, visit["id"])).fetchone()[0]
    when = _time(at, now, last or visit["arrived_at"], "The screen cannot be before the stay began or the last screen.")
    if _age(person["dob"], when.date()) < MIN_AGE:
        raise DeliriumError("This screen is for adults aged 18 or over.")
    total = ALERTNESS[alertness][1] + AMT4[amt4][1] + MONTHS[months][1] + CHANGE[change][1]
    sid = db.execute("""INSERT INTO delirium_screens(clinic_id, patient_id, visit_id, alertness, amt4, months, change, total, band, reason, screened_at,
                        screened_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, visit["patient_id"], visit["id"], alertness, amt4, months, change, total, band(total), reason, to_str(when),
                      user["id"])).lastrowid
    audit.log(db, cid, user["id"], "delirium.screen", "visit", visit["id"], str(total))
    return sid


def assess(db, clinic, user, screen_id, outcome, at=None, now=None):
    """A dentist or a manager records the clinical assessment after a screen of 4 or more."""
    cid, now = clinic["id"], _now(clinic, now)
    if not permissions.can_sign(user):
        raise DeliriumError("Only a dentist or a manager can record the clinical assessment.")
    row = db.execute("SELECT * FROM delirium_screens WHERE id = ? AND clinic_id = ?", (screen_id, cid)).fetchone() if _id(screen_id) else None
    if not row:
        raise DeliriumError("That screen was not found.")
    if row["band"] != "delirium":
        raise DeliriumError("The clinical assessment follows a screen of 4 or more.")
    if row["outcome"]:
        raise DeliriumError("The clinical assessment is already recorded.")
    _pick(outcome, OUTCOMES, "Pick the outcome, from the list.")
    when = _time(at, now, row["screened_at"], "The assessment cannot be before the screen.")
    db.execute("UPDATE delirium_screens SET outcome = ?, assessed_at = ?, assessed_by = ? WHERE id = ? AND clinic_id = ?",
               (outcome, to_str(when), user["id"], row["id"], cid))
    audit.log(db, cid, user["id"], "delirium.assess", "visit", row["visit_id"], outcome)


def board(db, clinic, now=None):
    """Stays going on: people 65 or over not screened yet, screens of 4 or more waiting for the assessment, and people found to have delirium."""
    cid, now = clinic["id"], _now(clinic, now)
    rows = db.execute("""SELECT v.*, p.first_name, p.last_name, p.dob FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                         WHERE v.clinic_id = ? AND v.status = 'in' AND v.visit_type IN ('inpatient','day_case') ORDER BY v.arrived_at, v.id""",
                      (cid,)).fetchall()
    out = {"unscreened": [], "waiting": [], "delirium": []}
    for v in rows:
        screens = db.execute("SELECT * FROM delirium_screens WHERE clinic_id = ? AND visit_id = ? ORDER BY screened_at, id", (cid, v["id"])).fetchall()
        if not screens:
            if v["dob"] and _age(v["dob"], now.date()) >= BOARD_AGE:
                out["unscreened"].append(dict(v))
            continue
        for s in screens:
            if s["band"] == "delirium" and not s["outcome"]:
                out["waiting"].append(dict(v, screen_id=s["id"], screened_at=s["screened_at"], total=s["total"]))
        if any(s["outcome"] == "delirium" for s in screens):
            out["delirium"].append(dict(v))
    return out


def for_visit(db, cid, visit_id):
    return db.execute("SELECT * FROM delirium_screens WHERE clinic_id = ? AND visit_id = ? ORDER BY screened_at, id", (cid, visit_id)).fetchall()


def report(db, clinic, start, end):
    """Stays started between two dates (at most a year apart) for people 65 or over: how many, the share screened; and every screen on those stays
    by band, the assessments done and the delirium found."""
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise DeliriumError("Give both dates as 2026-12-31.")
    if last < first:
        raise DeliriumError("The end date must not be before the start date.")
    if (last - first).days > 366:
        raise DeliriumError("Pick a range of one year or less.")
    cid = clinic["id"]
    stays = db.execute("""SELECT v.id, v.arrived_at, p.dob FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                          WHERE v.clinic_id = ? AND v.visit_type IN ('inpatient','day_case') AND v.arrived_at IS NOT NULL
                            AND substr(v.arrived_at, 1, 10) BETWEEN ? AND ?""", (cid, first.isoformat(), last.isoformat())).fetchall()
    counted = screened = assessed = found = 0
    bands = {k: 0 for k in BANDS}
    for v in stays:
        if not v["dob"] or _age(v["dob"], parse_dt(v["arrived_at"]).date()) < BOARD_AGE:
            continue
        counted += 1
        screens = db.execute("SELECT band, outcome FROM delirium_screens WHERE clinic_id = ? AND visit_id = ?", (cid, v["id"])).fetchall()
        screened += bool(screens)
        for s in screens:
            bands[s["band"]] += 1
            assessed += bool(s["outcome"])
        found += any(s["outcome"] == "delirium" for s in screens)
    return {"stays": counted, "screened": round(100 * screened / counted) if counted else None, "bands": bands, "assessed": assessed,
            "delirium": found}
