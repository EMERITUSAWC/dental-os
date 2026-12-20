"""Pressure ulcer prevention and care for adults admitted (version 0.156).

NICE guideline CG179 (pressure ulcers: prevention and management) asks hospitals to assess and document pressure ulcer risk for every adult
admitted, using clinical judgement (a validated scale such as Braden, Waterlow or Norton may support it), to reassess when the person's clinical
condition changes, to offer a skin assessment by a trained professional to adults at high risk, and to change the position of adults at risk at
least every 6 hours and of adults at high risk at least every 4 hours.

Here, on an inpatient stay or day case for a person aged 18 or over, a clinician records each risk assessment (not at risk, at risk, high risk;
the scale used and its score, if any; and whether the skin was assessed), every change of position, and any pressure ulcer found: where it is (a
short word or two), its category in the international classification (category 1 to 4, unstageable, deep tissue injury; a mucous membrane ulcer is
recorded without a category), whether it was there on admission, and whether a medical device caused it. An ulcer can be marked healed.
The board shows, for stays going on, those not yet assessed, those at high risk with no skin assessment, and those whose last change of position
(or assessment, if none since) is older than the limit for their risk. The report gives, for a range of days, the stays started, the share
assessed, how many were at risk and high risk, the share of high risk with a skin assessment, and the ulcers found by category, split into present
on admission and acquired during the stay. The scales' questions are not built in. Audit entries never carry the site."""
from . import audit, permissions, visits as V
from .timeutil import now_local, parse_date, parse_dt, to_str

RISKS = {"none": "Not at risk", "at_risk": "At risk", "high": "High risk"}
SCALES = {"judgement": "Clinical judgement", "braden": "Braden", "waterlow": "Waterlow", "norton": "Norton"}
CATEGORIES = {"1": "Category 1", "2": "Category 2", "3": "Category 3", "4": "Category 4", "unstageable": "Unstageable",
              "deep_tissue": "Deep tissue injury", "mucosal": "Mucous membrane (no category)"}
TURN_HOURS = {"at_risk": 6, "high": 4}
STAY_TYPES = ("inpatient", "day_case")
MIN_AGE, MAX_SITE = 18, 40
TIME_HELP = "Give the time as 2026-12-31 14:30."


class PressureError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _clinical(user):
    if not permissions.can_clinical(user):
        raise PressureError("Only clinical staff can record pressure care.")


def _time(at, now, floor, too_early):
    if at in (None, ""):
        when = now
    else:
        try:
            when = parse_dt(str(at).strip().replace("T", " ")[:16])
        except ValueError:
            raise PressureError(TIME_HELP)
    if when > now:
        raise PressureError("The time cannot be in the future.")
    if when < parse_dt(floor):
        raise PressureError(too_early)
    return when


def _age(dob, on):
    born = parse_date(dob)
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def _stay(db, clinic, visit_id):
    visit = V.get(db, clinic["id"], visit_id) if _id(visit_id) else None
    if not visit or visit["visit_type"] not in STAY_TYPES or visit["status"] != "in":
        raise PressureError("Pick an inpatient stay or day case that is going on.")
    person = db.execute("SELECT dob FROM patients WHERE id = ? AND clinic_id = ?", (visit["patient_id"], clinic["id"])).fetchone()
    if not person or not person["dob"]:
        raise PressureError("Add the date of birth first: this record is for adults.")
    return visit, person


def assess(db, clinic, user, visit_id, risk, scale="judgement", score=None, skin_checked=False, at=None, now=None):
    """Record a risk assessment. The first on a stay is the one on admission; later ones are reassessments."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    visit, person = _stay(db, clinic, visit_id)
    if not isinstance(risk, str) or risk not in RISKS:
        raise PressureError("Pick the pressure ulcer risk, from the list.")
    if not isinstance(scale, str) or scale not in SCALES:
        raise PressureError("Pick the scale used, or clinical judgement.")
    if scale == "judgement" and score is not None:
        raise PressureError("A score goes with a scale, not with clinical judgement alone.")
    if scale != "judgement" and (not _id(score) or not 0 <= score <= 99):
        raise PressureError("Give the score on the scale, as a whole number.")
    last = db.execute("SELECT MAX(assessed_at) FROM pressure_assessments WHERE clinic_id = ? AND visit_id = ?", (cid, visit["id"])).fetchone()[0]
    when = _time(at, now, last or visit["arrived_at"], "The assessment cannot be before the stay began or the last assessment.")
    if _age(person["dob"], when.date()) < MIN_AGE:
        raise PressureError("This record is for adults aged 18 or over.")
    aid = db.execute("""INSERT INTO pressure_assessments(clinic_id, patient_id, visit_id, kind, risk, scale, score, skin_checked, assessed_at, assessed_by)
                        VALUES (?,?,?,?,?,?,?,?,?,?)""", (cid, visit["patient_id"], visit["id"], "review" if last else "admission", risk, scale, score,
                                                          1 if skin_checked is True else 0, to_str(when), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "pressure.assess", "visit", visit["id"], risk)
    return aid


def _latest(db, cid, visit_id):
    return db.execute("SELECT * FROM pressure_assessments WHERE clinic_id = ? AND visit_id = ? ORDER BY assessed_at DESC, id DESC LIMIT 1",
                      (cid, visit_id)).fetchone()


def turn(db, clinic, user, visit_id, at=None, now=None):
    """The person's position was changed."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    visit, _ = _stay(db, clinic, visit_id)
    latest = _latest(db, cid, visit["id"])
    if not latest:
        raise PressureError("Assess the pressure ulcer risk first.")
    last = db.execute("SELECT MAX(turned_at) FROM pressure_turns WHERE clinic_id = ? AND visit_id = ?", (cid, visit["id"])).fetchone()[0]
    floor = max(x for x in (latest["assessed_at"], last) if x)
    when = _time(at, now, floor, "The change of position cannot be before the last one or the assessment.")
    if last and to_str(when) == last:
        raise PressureError("A change of position is already recorded at that minute.")
    db.execute("INSERT INTO pressure_turns(clinic_id, patient_id, visit_id, turned_at, turned_by) VALUES (?,?,?,?,?)",
               (cid, visit["patient_id"], visit["id"], to_str(when), user["id"]))
    audit.log(db, cid, user["id"], "pressure.turn", "visit", visit["id"], "")


def add_ulcer(db, clinic, user, visit_id, site, category, on_admission, device_related=False, at=None, now=None):
    """Record a pressure ulcer found on the person during this stay."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    visit, _ = _stay(db, clinic, visit_id)
    site = " ".join(site.split()) if isinstance(site, str) else ""
    if len(site) < 2:
        raise PressureError("Say where the ulcer is.")
    if len(site) > MAX_SITE:
        raise PressureError("Keep where the ulcer is to 40 characters.")
    if not isinstance(category, str) or category not in CATEGORIES:
        raise PressureError("Pick the category, from the list.")
    if not isinstance(on_admission, bool):
        raise PressureError("Say whether the ulcer was there on admission.")
    when = _time(at, now, visit["arrived_at"], "The ulcer cannot be found before the stay began.")
    uid = db.execute("""INSERT INTO pressure_ulcers(clinic_id, patient_id, visit_id, site, category, on_admission, device_related, found_at, found_by)
                        VALUES (?,?,?,?,?,?,?,?,?)""", (cid, visit["patient_id"], visit["id"], site, category, 1 if on_admission else 0,
                                                        1 if device_related is True else 0, to_str(when), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "pressure.ulcer", "visit", visit["id"], category)
    return uid


def heal(db, clinic, user, ulcer_id, at=None, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    row = db.execute("SELECT * FROM pressure_ulcers WHERE id = ? AND clinic_id = ?", (ulcer_id, cid)).fetchone() if _id(ulcer_id) else None
    if not row:
        raise PressureError("That ulcer was not found.")
    if row["healed_at"]:
        raise PressureError("That ulcer is already marked healed.")
    when = _time(at, now, row["found_at"], "An ulcer cannot heal before it was found.")
    db.execute("UPDATE pressure_ulcers SET healed_at = ?, healed_by = ? WHERE id = ? AND clinic_id = ?", (to_str(when), user["id"], row["id"], cid))
    audit.log(db, cid, user["id"], "pressure.heal", "visit", row["visit_id"], "")


def _hours(a, b):
    return (parse_dt(b) - parse_dt(a)).total_seconds() / 3600


def due(db, cid, visit_id, now):
    """For one stay: the latest assessment, when the position was last changed (or the assessment, if none since), the hours since, and whether
    a change of position is overdue for the risk."""
    latest = _latest(db, cid, visit_id)
    if not latest or latest["risk"] not in TURN_HOURS:
        return {"latest": latest, "since": None, "hours": None, "overdue": False}
    last = db.execute("SELECT MAX(turned_at) FROM pressure_turns WHERE clinic_id = ? AND visit_id = ?", (cid, visit_id)).fetchone()[0]
    since = max(x for x in (latest["assessed_at"], last) if x)
    hours = _hours(since, to_str(now))
    return {"latest": latest, "since": since, "hours": max(0, int(hours)), "overdue": hours > TURN_HOURS[latest["risk"]]}


def board(db, clinic, now=None):
    """Stays going on for adults: not assessed yet, high risk with no skin assessment, and changes of position overdue."""
    cid, now = clinic["id"], _now(clinic, now)
    rows = db.execute("""SELECT v.*, p.first_name, p.last_name, p.dob FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                         WHERE v.clinic_id = ? AND v.status = 'in' AND v.visit_type IN ('inpatient','day_case') ORDER BY v.arrived_at, v.id""",
                      (cid,)).fetchall()
    out = {"unassessed": [], "no_skin": [], "turn_due": []}
    for v in rows:
        if not v["dob"] or _age(v["dob"], now.date()) < MIN_AGE:
            continue
        d = due(db, cid, v["id"], now)
        row = dict(v, **{k: d[k] for k in ("since", "hours")})
        if not d["latest"]:
            out["unassessed"].append(row)
            continue
        if d["latest"]["risk"] == "high" and not db.execute(
                "SELECT 1 FROM pressure_assessments WHERE clinic_id = ? AND visit_id = ? AND skin_checked = 1", (cid, v["id"])).fetchone():
            out["no_skin"].append(row)
        if d["overdue"]:
            out["turn_due"].append(row)
    return out


def for_visit(db, cid, visit_id, now):
    return {"assessments": db.execute("SELECT * FROM pressure_assessments WHERE clinic_id = ? AND visit_id = ? ORDER BY assessed_at, id",
                                      (cid, visit_id)).fetchall(),
            "turns": db.execute("SELECT * FROM pressure_turns WHERE clinic_id = ? AND visit_id = ? ORDER BY turned_at DESC LIMIT 12",
                                (cid, visit_id)).fetchall(),
            "ulcers": db.execute("SELECT * FROM pressure_ulcers WHERE clinic_id = ? AND visit_id = ? ORDER BY found_at, id", (cid, visit_id)).fetchall(),
            "due": due(db, cid, visit_id, now)}


def report(db, clinic, start, end):
    """Stays started between two dates (at most a year apart) for adults: how many, the share assessed, at risk and high risk at their highest,
    the share of high risk with a skin assessment, and the ulcers found during those stays by category, present on admission or acquired."""
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise PressureError("Give both dates as 2026-12-31.")
    if last < first:
        raise PressureError("The end date must not be before the start date.")
    if (last - first).days > 366:
        raise PressureError("Pick a range of one year or less.")
    cid = clinic["id"]
    stays = db.execute("""SELECT v.id, v.arrived_at, p.dob FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                          WHERE v.clinic_id = ? AND v.visit_type IN ('inpatient','day_case') AND v.arrived_at IS NOT NULL
                            AND substr(v.arrived_at, 1, 10) BETWEEN ? AND ?""", (cid, first.isoformat(), last.isoformat())).fetchall()
    counted, assessed, at_risk, high, skin = 0, 0, 0, 0, 0
    ulcers = {"on_admission": {k: 0 for k in CATEGORIES}, "acquired": {k: 0 for k in CATEGORIES}}
    for v in stays:
        if not v["dob"] or _age(v["dob"], parse_dt(v["arrived_at"]).date()) < MIN_AGE:
            continue
        counted += 1
        risks = [r["risk"] for r in db.execute("SELECT risk FROM pressure_assessments WHERE clinic_id = ? AND visit_id = ?", (cid, v["id"]))]
        if risks:
            assessed += 1
        if "high" in risks:
            high += 1
            skin += bool(db.execute("SELECT 1 FROM pressure_assessments WHERE clinic_id = ? AND visit_id = ? AND skin_checked = 1",
                                    (cid, v["id"])).fetchone())
        elif "at_risk" in risks:
            at_risk += 1
        for u in db.execute("SELECT category, on_admission FROM pressure_ulcers WHERE clinic_id = ? AND visit_id = ?", (cid, v["id"])):
            ulcers["on_admission" if u["on_admission"] else "acquired"][u["category"]] += 1
    return {"stays": counted, "assessed": round(100 * assessed / counted) if counted else None, "at_risk": at_risk, "high": high,
            "skin_checked": round(100 * skin / high) if high else None, "ulcers": ulcers}
