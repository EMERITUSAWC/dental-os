"""Venous thromboembolism (VTE) risk assessment for people aged 16 or over who are admitted (version 0.162).

Blood clots in the legs or lungs that start in hospital are often preventable. NICE guideline NG89 (VTE in over 16s) asks hospitals to assess every
medical, surgical and trauma patient for VTE risk and bleeding risk as soon as possible after admission, or by the time of the first consultant
review, using a published tool; to reassess at the consultant review or when the person's condition changes; to weigh the VTE risk against the
bleeding risk before drug prophylaxis; to start drug prophylaxis for medical patients as soon as possible and within 14 hours of the decision to
admit; and to give people at increased risk spoken and written information before prophylaxis is offered.

Here a clinician records each assessment on an inpatient stay or day case: the result of the clinic's chosen tool (VTE risk increased or not,
bleeding risk increased or not), the plan (drug prophylaxis, mechanical, both, or none) and whether the information was given. The first is the
admission assessment and later ones are reassessments. The first dose of drug prophylaxis is recorded with its time. The decision to admit is the
emergency department's decision time when the stay began there, otherwise the start of the stay.
The list shows stays going on with no assessment yet, and stays where drug prophylaxis is planned but not given 14 hours after the decision to
admit. The report gives, for a range of days, the stays started, the share assessed, the share assessed by 24 hours (a measure, not a NICE rule),
the people at increased risk and the share given information, and the share of drug prophylaxis started within 14 hours.
The tool's questions are not built in: each clinic uses the published tool it has chosen and records the result. Audit entries give the result and
the plan, never a note."""
from statistics import median

from . import audit, permissions, visits as V
from .timeutil import now_local, parse_date, parse_dt, to_str

RISK = {"increased": "Increased", "not_increased": "Not increased"}
PLANS = {"drug": "Drug prophylaxis", "mechanical": "Mechanical prophylaxis", "both": "Drug and mechanical", "none": "No prophylaxis"}
STAY_TYPES = ("inpatient", "day_case")
START_HOURS, MEASURE_HOURS, MIN_AGE = 14, 24, 16
TIME_HELP = "Give the time as 2026-12-31 14:30."


class VteError(Exception):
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
            raise VteError(TIME_HELP)
    if when > now:
        raise VteError("The time cannot be in the future.")
    if when < parse_dt(floor):
        raise VteError(too_early)
    return when


def _age(dob, on):
    born = parse_date(dob)
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def admitted_at(db, cid, visit):
    """The decision to admit: the emergency department's decision to admit when the stay began there, otherwise the start of the stay."""
    if visit["from_visit_id"]:
        ep = db.execute("SELECT decision, decision_at FROM ed_episodes WHERE clinic_id = ? AND visit_id = ?", (cid, visit["from_visit_id"])).fetchone()
        if ep and ep["decision"] == "admit" and ep["decision_at"]:
            return ep["decision_at"]
    return visit["arrived_at"]


def _stay(db, clinic, visit_id):
    visit = V.get(db, clinic["id"], visit_id) if _id(visit_id) else None
    if not visit or visit["visit_type"] not in STAY_TYPES or visit["status"] != "in":
        raise VteError("Pick an inpatient stay or day case that is going on.")
    return visit


def assess(db, clinic, user, visit_id, vte_risk, bleeding_risk, plan, info_given=False, at=None, now=None):
    """Record an assessment. The first on a stay is the admission assessment; later ones are reassessments."""
    cid, now = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise VteError("Only clinical staff can record a VTE assessment.")
    visit = _stay(db, clinic, visit_id)
    person = db.execute("SELECT dob FROM patients WHERE id = ? AND clinic_id = ?", (visit["patient_id"], cid)).fetchone()
    if not person or not person["dob"]:
        raise VteError("Add the date of birth first: this assessment is for people aged 16 or over.")
    if not isinstance(vte_risk, str) or vte_risk not in RISK:
        raise VteError("Pick whether the VTE risk is increased.")
    if not isinstance(bleeding_risk, str) or bleeding_risk not in RISK:
        raise VteError("Pick whether the bleeding risk is increased.")
    if not isinstance(plan, str) or plan not in PLANS:
        raise VteError("Pick the prophylaxis plan, from the list.")
    if vte_risk == "increased" and plan != "none" and info_given is not True:
        raise VteError("Give the person spoken and written information before prophylaxis is offered.")
    if vte_risk == "not_increased" and plan != "none":
        raise VteError("Prophylaxis is planned only when the VTE risk is increased.")
    last = db.execute("SELECT MAX(assessed_at) FROM vte_assessments WHERE clinic_id = ? AND visit_id = ?", (cid, visit["id"])).fetchone()[0]
    when = _time(at, now, last or visit["arrived_at"], "The assessment cannot be before the stay began or the last assessment.")
    if _age(person["dob"], when.date()) < MIN_AGE:
        raise VteError("This assessment is for people aged 16 or over.")
    kind = "review" if last else "admission"
    aid = db.execute("""INSERT INTO vte_assessments(clinic_id, patient_id, visit_id, kind, vte_risk, bleeding_risk, plan, info_given, assessed_at, assessed_by)
                        VALUES (?,?,?,?,?,?,?,?,?,?)""", (cid, visit["patient_id"], visit["id"], kind, vte_risk, bleeding_risk, plan,
                                                          1 if info_given is True else 0, to_str(when), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "vte." + kind, "visit", visit["id"], f"{vte_risk}, bleeding {bleeding_risk}, {plan}")
    return aid


def _latest(db, cid, visit_id):
    return db.execute("SELECT * FROM vte_assessments WHERE clinic_id = ? AND visit_id = ? ORDER BY assessed_at DESC, id DESC LIMIT 1",
                      (cid, visit_id)).fetchone()


def first_dose(db, clinic, user, visit_id, at=None, now=None):
    """The first dose of drug prophylaxis was given. Once per stay, after an assessment that plans it."""
    cid, now = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise VteError("Only clinical staff can record a VTE assessment.")
    visit = _stay(db, clinic, visit_id)
    latest = _latest(db, cid, visit["id"])
    if not latest or latest["plan"] not in ("drug", "both"):
        raise VteError("No drug prophylaxis is planned for this stay.")
    if db.execute("SELECT 1 FROM vte_doses WHERE clinic_id = ? AND visit_id = ?", (cid, visit["id"])).fetchone():
        raise VteError("The first dose is already recorded.")
    when = _time(at, now, latest["assessed_at"], "The first dose cannot be before the assessment that planned it.")
    db.execute("INSERT INTO vte_doses(clinic_id, patient_id, visit_id, given_at, given_by) VALUES (?,?,?,?,?)",
               (cid, visit["patient_id"], visit["id"], to_str(when), user["id"]))
    audit.log(db, cid, user["id"], "vte.first_dose", "visit", visit["id"], "")


def _hours(a, b):
    return (parse_dt(b) - parse_dt(a)).total_seconds() / 3600


def worklist(db, clinic, now=None):
    """Stays going on for people aged 16 or over: those with no assessment yet (longest first), and those with drug prophylaxis planned but not
    given 14 hours after the decision to admit."""
    cid, now = clinic["id"], _now(clinic, now)
    rows = db.execute("""SELECT v.*, p.first_name, p.last_name, p.dob FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                         WHERE v.clinic_id = ? AND v.status = 'in' AND v.visit_type IN ('inpatient','day_case') ORDER BY v.arrived_at, v.id""",
                      (cid,)).fetchall()
    unassessed, late = [], []
    for v in rows:
        if not v["dob"] or _age(v["dob"], now.date()) < MIN_AGE:
            continue
        latest = _latest(db, cid, v["id"])
        since = admitted_at(db, cid, v)
        d = dict(v, hours=max(0, int(_hours(since, to_str(now)))), admitted_at=since)
        if not latest:
            unassessed.append(d)
        elif latest["plan"] in ("drug", "both") and not db.execute("SELECT 1 FROM vte_doses WHERE clinic_id = ? AND visit_id = ?",
                                                                    (cid, v["id"])).fetchone() and _hours(since, to_str(now)) > START_HOURS:
            late.append(d)
    return {"unassessed": unassessed, "late": late}


def for_visit(db, cid, visit_id):
    return {"assessments": db.execute("SELECT * FROM vte_assessments WHERE clinic_id = ? AND visit_id = ? ORDER BY assessed_at, id", (cid, visit_id)).fetchall(),
            "dose": db.execute("SELECT * FROM vte_doses WHERE clinic_id = ? AND visit_id = ?", (cid, visit_id)).fetchone()}


def report(db, clinic, start, end):
    """Stays started between two dates (at most a year apart), for people 16 or over on the day: how many, the share assessed and assessed within
    24 hours of the decision to admit, how many were at increased risk and the share of those given information, and the share of stays with drug
    prophylaxis planned at admission whose first dose came within 14 hours."""
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise VteError("Give both dates as 2026-12-31.")
    if last < first:
        raise VteError("The end date must not be before the start date.")
    if (last - first).days > 366:
        raise VteError("Pick a range of one year or less.")
    cid = clinic["id"]
    stays = db.execute("""SELECT v.*, p.dob FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                          WHERE v.clinic_id = ? AND v.visit_type IN ('inpatient','day_case') AND v.arrived_at IS NOT NULL
                            AND substr(v.arrived_at, 1, 10) BETWEEN ? AND ?""", (cid, first.isoformat(), last.isoformat())).fetchall()

    def pct(part, whole):
        return round(100 * part / whole) if whole else None

    counted, assessed, in_time, at_risk, informed, planned, started, waits = 0, 0, 0, 0, 0, 0, 0, []
    for v in stays:
        if not v["dob"] or _age(v["dob"], parse_dt(v["arrived_at"]).date()) < MIN_AGE:
            continue
        counted += 1
        a = db.execute("SELECT * FROM vte_assessments WHERE clinic_id = ? AND visit_id = ? AND kind = 'admission'", (cid, v["id"])).fetchone()
        if not a:
            continue
        since = admitted_at(db, cid, v)
        assessed += 1
        in_time += _hours(since, a["assessed_at"]) <= MEASURE_HOURS
        if a["vte_risk"] == "increased":
            at_risk += 1
            informed += a["info_given"] == 1
        if a["plan"] in ("drug", "both"):
            planned += 1
            dose = db.execute("SELECT given_at FROM vte_doses WHERE clinic_id = ? AND visit_id = ?", (cid, v["id"])).fetchone()
            if dose:
                waits.append(_hours(since, dose["given_at"]))
                started += _hours(since, dose["given_at"]) <= START_HOURS
    return {"stays": counted, "assessed": pct(assessed, counted), "assessed_24h": pct(in_time, counted), "increased": at_risk,
            "informed": pct(informed, at_risk), "drug_planned": planned, "started_14h": pct(started, planned),
            "median_hours_to_dose": round(median(waits), 1) if waits else None}
