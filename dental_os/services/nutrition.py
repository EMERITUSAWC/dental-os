"""Nutrition screening for adults admitted, with the Malnutrition Universal Screening Tool ('MUST') (version 0.166).

NICE guideline CG32 (nutrition support for adults) asks that all hospital inpatients are screened for malnutrition on admission, and that
screening is repeated weekly. BAPEN's 'MUST', for adults, scores three things: body mass index (above 20 scores 0, 18.5 to 20 scores 1, below
18.5 scores 2), unplanned weight loss in the past 3 to 6 months (under 5% scores 0, 5 to 10% scores 1, over 10% scores 2), and the acute disease
effect (2 more when the person is acutely ill and has had, or is likely to have, no nutritional intake for more than 5 days). A total of 0 is low
risk, 1 medium and 2 or more high. When neither the body mass index nor the weight loss can be found, the risk is judged on subjective criteria.
In hospital: low risk, routine care and screen again weekly; medium risk, record food intake for 3 days and screen again weekly; high risk,
refer to a dietitian or the nutrition support team.

Here, on an inpatient stay or day case for a person aged 18 or over, a clinician records each screen: the weight and height measured (the body
mass index is worked out), the usual weight 3 to 6 months ago if known (the weight loss is worked out), and the acute disease effect; or, when
neither can be found, the risk judged. A clinician marks the referral to a dietitian for a person at high risk. The board shows, for stays going
on, adults not screened yet, screens due again (more than 7 days old), and people at high risk not yet referred. The report gives, for a range of
days, the stays started for adults, the share screened, how many were at each risk at their latest screen, and the share at high risk referred."""
from datetime import timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from . import audit, permissions, visits as V
from .timeutil import now_local, parse_date, parse_dt, to_str

RISKS = {"low": "Low risk", "medium": "Medium risk", "high": "High risk"}
NEXT_STEP = {"low": "Routine care; screen again weekly", "medium": "Record food intake for 3 days; screen again weekly",
             "high": "Refer to a dietitian or the nutrition support team"}
STAY_TYPES = ("inpatient", "day_case")
MIN_AGE, REVIEW_DAYS = 18, 7
WEIGHT = (Decimal("2"), Decimal("400"))
HEIGHT = (50, 250)
TIME_HELP = "Give the time as 2026-12-31 14:30."


class NutritionError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _clinical(user):
    if not permissions.can_clinical(user):
        raise NutritionError("Only clinical staff can record nutrition screening.")


def _time(at, now, floor, too_early):
    if at in (None, ""):
        when = now
    else:
        try:
            when = parse_dt(str(at).strip().replace("T", " ")[:16])
        except ValueError:
            raise NutritionError(TIME_HELP)
    if when > now:
        raise NutritionError("The time cannot be in the future.")
    if when < parse_dt(floor):
        raise NutritionError(too_early)
    return when


def _age(dob, on):
    born = parse_date(dob)
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def _stay(db, clinic, visit_id):
    visit = V.get(db, clinic["id"], visit_id) if _id(visit_id) else None
    if not visit or visit["visit_type"] not in STAY_TYPES or visit["status"] != "in":
        raise NutritionError("Pick an inpatient stay or day case that is going on.")
    person = db.execute("SELECT dob FROM patients WHERE id = ? AND clinic_id = ?", (visit["patient_id"], clinic["id"])).fetchone()
    if not person or not person["dob"]:
        raise NutritionError("Add the date of birth first: this screen is for adults.")
    return visit, person


def _kg(value, words):
    """A weight in kilograms with at most one decimal place, or None."""
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, str, Decimal)):
        raise NutritionError(words)
    try:
        kg = Decimal(str(value).strip())
    except InvalidOperation:
        raise NutritionError(words)
    if not kg.is_finite() or kg != kg.quantize(Decimal("0.1")) or not WEIGHT[0] <= kg <= WEIGHT[1]:
        raise NutritionError(words)
    return kg.quantize(Decimal("0.1"))


def bmi(weight, height_cm):
    """Body mass index to one decimal place."""
    metres = Decimal(height_cm) / 100
    return (weight / (metres * metres)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def bmi_score(value):
    return 0 if value > 20 else 1 if value >= Decimal("18.5") else 2


def loss_percent(weight, usual):
    return ((usual - weight) * 100 / usual).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def loss_score(percent):
    return 0 if percent < 5 else 1 if percent <= 10 else 2


def risk_of(total):
    return "low" if total == 0 else "medium" if total == 1 else "high"


def screen(db, clinic, user, visit_id, weight=None, height_cm=None, usual_weight=None, acute=False, judged=None, at=None, now=None):
    """Record a 'MUST' screen. weight and usual_weight in kg (one decimal at most), height in whole centimetres. judged is the risk when neither
    the body mass index nor the weight loss can be found, and only then."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    visit, person = _stay(db, clinic, visit_id)
    kg = _kg(weight, "Give the weight in kg, from 2 to 400, with at most one decimal place.")
    usual = _kg(usual_weight, "Give the usual weight in kg, from 2 to 400, with at most one decimal place.")
    if height_cm is not None and (not _id(height_cm) or not HEIGHT[0] <= height_cm <= HEIGHT[1]):
        raise NutritionError("Give the height in whole centimetres, from 50 to 250.")
    if not isinstance(acute, bool):
        raise NutritionError("Say whether the person is acutely ill with no intake for more than 5 days.")
    if usual is not None and kg is None:
        raise NutritionError("Give today's weight to work out the weight loss.")
    value = bmi(kg, height_cm) if kg is not None and height_cm is not None else None
    loss = loss_percent(kg, usual) if usual is not None else None
    if value is None and loss is None:
        if not isinstance(judged, str) or judged not in RISKS:
            raise NutritionError("With no body mass index and no weight loss, pick the risk judged.")
        risk, total = judged, None
        method = "judged"
    else:
        if judged is not None:
            raise NutritionError("The risk is worked out from the measurements; leave the judged risk empty.")
        total = (bmi_score(value) if value is not None else 0) + (loss_score(loss) if loss is not None else 0) + (2 if acute else 0)
        risk, method = risk_of(total), "measured"
    last = db.execute("SELECT MAX(screened_at) FROM nutrition_screens WHERE clinic_id = ? AND visit_id = ?", (cid, visit["id"])).fetchone()[0]
    when = _time(at, now, last or visit["arrived_at"], "The screen cannot be before the stay began or the last screen.")
    if _age(person["dob"], when.date()) < MIN_AGE:
        raise NutritionError("'MUST' is for adults aged 18 or over.")
    sid = db.execute("""INSERT INTO nutrition_screens(clinic_id, patient_id, visit_id, kind, weight_kg, height_cm, bmi, usual_weight_kg, loss_percent,
                        acute, method, total, risk, screened_at, screened_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, visit["patient_id"], visit["id"], "review" if last else "admission", None if kg is None else str(kg), height_cm,
                      None if value is None else str(value), None if usual is None else str(usual), None if loss is None else str(loss),
                      1 if acute else 0, method, total, risk, to_str(when), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "nutrition.screen", "visit", visit["id"], risk)
    return sid


def refer(db, clinic, user, screen_id, at=None, now=None):
    """The person at high risk was referred to a dietitian or the nutrition support team."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    row = db.execute("SELECT * FROM nutrition_screens WHERE id = ? AND clinic_id = ?", (screen_id, cid)).fetchone() if _id(screen_id) else None
    if not row:
        raise NutritionError("That screen was not found.")
    if row["risk"] != "high":
        raise NutritionError("A referral is recorded for a person at high risk.")
    if row["referred_at"]:
        raise NutritionError("The referral is already recorded.")
    when = _time(at, now, row["screened_at"], "The referral cannot be before the screen.")
    db.execute("UPDATE nutrition_screens SET referred_at = ?, referred_by = ? WHERE id = ? AND clinic_id = ?", (to_str(when), user["id"], row["id"], cid))
    audit.log(db, cid, user["id"], "nutrition.refer", "visit", row["visit_id"], "")


def _latest(db, cid, visit_id):
    return db.execute("SELECT * FROM nutrition_screens WHERE clinic_id = ? AND visit_id = ? ORDER BY screened_at DESC, id DESC LIMIT 1",
                      (cid, visit_id)).fetchone()


def board(db, clinic, now=None):
    """Stays going on for adults: not screened yet, screens due again, and high risk not referred."""
    cid, now = clinic["id"], _now(clinic, now)
    rows = db.execute("""SELECT v.*, p.first_name, p.last_name, p.dob FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                         WHERE v.clinic_id = ? AND v.status = 'in' AND v.visit_type IN ('inpatient','day_case') ORDER BY v.arrived_at, v.id""",
                      (cid,)).fetchall()
    out = {"unscreened": [], "due": [], "not_referred": []}
    for v in rows:
        if not v["dob"] or _age(v["dob"], now.date()) < MIN_AGE:
            continue
        latest = _latest(db, cid, v["id"])
        if not latest:
            out["unscreened"].append(dict(v))
            continue
        if parse_dt(latest["screened_at"]) + timedelta(days=REVIEW_DAYS) < now:
            out["due"].append(dict(v, last=latest["screened_at"]))
        if latest["risk"] == "high" and not latest["referred_at"]:
            out["not_referred"].append(dict(v, screen_id=latest["id"]))
    return out


def for_visit(db, cid, visit_id):
    return db.execute("SELECT * FROM nutrition_screens WHERE clinic_id = ? AND visit_id = ? ORDER BY screened_at, id", (cid, visit_id)).fetchall()


def report(db, clinic, start, end):
    """Stays started between two dates (at most a year apart) for adults: how many, the share screened, the risk at the latest screen, and the
    share whose latest screen was high risk with a referral."""
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise NutritionError("Give both dates as 2026-12-31.")
    if last < first:
        raise NutritionError("The end date must not be before the start date.")
    if (last - first).days > 366:
        raise NutritionError("Pick a range of one year or less.")
    cid = clinic["id"]
    stays = db.execute("""SELECT v.id, v.arrived_at, p.dob FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                          WHERE v.clinic_id = ? AND v.visit_type IN ('inpatient','day_case') AND v.arrived_at IS NOT NULL
                            AND substr(v.arrived_at, 1, 10) BETWEEN ? AND ?""", (cid, first.isoformat(), last.isoformat())).fetchall()
    counted, screened, referred = 0, 0, 0
    risks = {k: 0 for k in RISKS}
    for v in stays:
        if not v["dob"] or _age(v["dob"], parse_dt(v["arrived_at"]).date()) < MIN_AGE:
            continue
        counted += 1
        latest = _latest(db, cid, v["id"])
        if latest:
            screened += 1
            risks[latest["risk"]] += 1
            referred += bool(latest["risk"] == "high" and latest["referred_at"])
    return {"stays": counted, "screened": round(100 * screened / counted) if counted else None, "risks": risks,
            "referred": round(100 * referred / risks["high"]) if risks["high"] else None}
