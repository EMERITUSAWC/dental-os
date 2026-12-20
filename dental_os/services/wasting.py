"""Children with wasting or nutritional oedema (version 0.152): the community and outpatient treatment register for children of 6 to 59 months.

The child welfare clinic (0.125) already marks a visit where a criterion for severe acute malnutrition is met. This register follows the child
through treatment. Each treatment visit keeps the mid-upper arm circumference (MUAC), any weight-for-height z-score the clinic worked out from the WHO
growth tables (the tables are not built in, so the z-score is typed or left blank), bilateral pitting oedema (none, +, ++ or +++), the weight and the
sachets of ready-to-use therapeutic food given.

Severe: a MUAC below 115 mm (WHO's diagnostic cut-off, used since the 2009 WHO and UNICEF joint statement), a weight-for-height z-score below -3, or
any nutritional oedema. Moderate: otherwise a MUAC below 125 mm or a z-score below -2. A case can only be opened from a visit that shows one of these.

Recovery, under WHO's 2023 guideline on the prevention and management of wasting and nutritional oedema: MUAC at 125 mm or more, a z-score at -2
or more (where one is recorded), and no oedema, at two outpatient visits in a row. A case can be closed as recovered only then; it can also be
closed as defaulted, referred, died or not responding. How often a child is seen is the clinic's choice, so the board shows the days since the last
visit rather than a deadline. Audit entries say what happened, never a measurement."""

from . import audit, permissions
from .childwelfare import MUAC_FROM_DAYS, MUAC_TO_DAYS, _child
from .maternity import STRIKE_REASONS, MaternityError, _date, _is_id, _today
from .timeutil import parse_date

OEDEMA = {"none": "None", "+": "+ (feet)", "++": "++ (feet and legs, hands or arms)", "+++": "+++ (generalised, including the face)"}
CATEGORIES = {"severe": "Severe wasting or oedema", "moderate": "Moderate wasting"}
CARE = {"outpatient": "Outpatient", "inpatient": "Inpatient"}
OUTCOMES = {"recovered": "Recovered", "defaulted": "Stopped coming", "referred": "Referred elsewhere", "died": "Died", "not_responding": "Not responding to treatment"}
SEVERE_MUAC, RECOVERED_MUAC = 115, 125


def classify(muac_mm, whz, oedema):
    """'severe', 'moderate' or None for one set of measurements."""
    if oedema != "none" or muac_mm < SEVERE_MUAC or (whz is not None and whz < -3):
        return "severe"
    if muac_mm < RECOVERED_MUAC or (whz is not None and whz < -2):
        return "moderate"
    return None


def well(v):
    return v["muac_mm"] >= RECOVERED_MUAC and v["oedema"] == "none" and (v["whz"] is None or v["whz"] >= -2)


def _measures(muac_mm, whz, oedema, weight_g, rutf):
    if not _is_id(muac_mm) or not 50 <= muac_mm <= 250:
        raise MaternityError("Give the arm measurement in millimetres, from 50 to 250.")
    if whz not in (None, ""):
        try:
            whz = round(float(whz), 1)
        except (TypeError, ValueError):
            raise MaternityError("Give the weight-for-height z-score as a number from -6 to 6, or leave it blank.")
        if not -6 <= whz <= 6:
            raise MaternityError("Give the weight-for-height z-score as a number from -6 to 6, or leave it blank.")
    else:
        whz = None
    if not isinstance(oedema, str) or oedema not in OEDEMA:
        raise MaternityError("Pick the oedema, from the list.")
    if not _is_id(weight_g) or not 1000 <= weight_g <= 40000:
        raise MaternityError("Give the weight in grams, from 1000 to 40000.")
    if not _is_id(rutf) or not 0 <= rutf <= 400:
        raise MaternityError("Give the sachets of therapeutic food as a whole number from 0 to 400.")
    return whz


def _day(seen_on, today):
    day = today if seen_on in (None, "") else _date(seen_on)
    if day > today:
        raise MaternityError("The date cannot be in the future.")
    return day


def open_case(db, clinic, user, pid, muac_mm, whz, oedema, weight_g, care, rutf=0, seen_on=None, now=None):
    """Open a case from the first treatment visit. Returns the case's id."""
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_clinical(user):
        raise MaternityError("Only clinical staff can treat wasting.")
    born = _child(db, clinic, pid)
    day = _day(seen_on, today)
    if not MUAC_FROM_DAYS <= (day - born).days <= MUAC_TO_DAYS:
        raise MaternityError("This register is for children from 6 to 59 months old.")
    whz = _measures(muac_mm, whz, oedema, weight_g, rutf)
    category = classify(muac_mm, whz, oedema)
    if not category:
        raise MaternityError("These measurements do not show wasting or oedema.")
    if not isinstance(care, str) or care not in CARE:
        raise MaternityError("Pick outpatient or inpatient care.")
    if db.execute("SELECT 1 FROM wasting_cases WHERE clinic_id = ? AND patient_id = ? AND outcome = '' AND void_reason = ''", (cid, pid)).fetchone():
        raise MaternityError("This child already has a case going on.")
    case_id = db.execute("INSERT INTO wasting_cases(clinic_id, patient_id, opened_on, category, care, recorded_by) VALUES (?,?,?,?,?,?)",
                         (cid, pid, day.isoformat(), category, care, user["id"])).lastrowid
    db.execute("""INSERT INTO wasting_visits(clinic_id, case_id, seen_on, muac_mm, whz, oedema, weight_g, rutf_sachets, recorded_by)
                  VALUES (?,?,?,?,?,?,?,?,?)""", (cid, case_id, day.isoformat(), muac_mm, whz, oedema, weight_g, rutf, user["id"]))
    audit.log(db, cid, user["id"], "wasting.open", "wasting_case", case_id, category)
    return case_id


def _case(db, cid, case_id):
    row = db.execute("SELECT * FROM wasting_cases WHERE id = ? AND clinic_id = ?", (case_id, cid)).fetchone() if _is_id(case_id) else None
    if not row or row["void_reason"]:
        raise MaternityError("That case was not found.")
    return row


def _visits(db, cid, case_id):
    return [dict(v) for v in db.execute("SELECT * FROM wasting_visits WHERE clinic_id = ? AND case_id = ? ORDER BY seen_on, id", (cid, case_id))]


def add_visit(db, clinic, user, case_id, muac_mm, whz, oedema, weight_g, rutf=0, seen_on=None, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_clinical(user):
        raise MaternityError("Only clinical staff can treat wasting.")
    case = _case(db, cid, case_id)
    if case["outcome"]:
        raise MaternityError("This case is closed.")
    day = _day(seen_on, today)
    whz = _measures(muac_mm, whz, oedema, weight_g, rutf)
    standing = [v for v in _visits(db, cid, case_id) if not v["void_reason"]]
    if standing and day.isoformat() < standing[-1]["seen_on"]:
        raise MaternityError("A visit cannot be before the last one.")
    if any(v["seen_on"] == day.isoformat() for v in standing):
        raise MaternityError("There is already a visit on that day.")
    vid = db.execute("""INSERT INTO wasting_visits(clinic_id, case_id, seen_on, muac_mm, whz, oedema, weight_g, rutf_sachets, recorded_by)
                        VALUES (?,?,?,?,?,?,?,?,?)""", (cid, case_id, day.isoformat(), muac_mm, whz, oedema, weight_g, rutf, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "wasting.visit", "wasting_case", case_id, "")
    return vid


def recovered(visits):
    """True when the last two standing visits both meet the recovery measures."""
    standing = [v for v in visits if not v["void_reason"]]
    return len(standing) >= 2 and well(standing[-1]) and well(standing[-2])


def close(db, clinic, user, case_id, outcome, closed_on=None, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_clinical(user):
        raise MaternityError("Only clinical staff can treat wasting.")
    case = _case(db, cid, case_id)
    if case["outcome"]:
        raise MaternityError("This case is closed.")
    if not isinstance(outcome, str) or outcome not in OUTCOMES:
        raise MaternityError("Pick the outcome, from the list.")
    visits = _visits(db, cid, case_id)
    if outcome == "recovered" and not recovered(visits):
        raise MaternityError("Recovery needs two visits in a row with the arm at 125 mm or more, no oedema and any z-score at -2 or more.")
    day = _day(closed_on, today)
    last = max(v["seen_on"] for v in visits if not v["void_reason"]) if any(not v["void_reason"] for v in visits) else case["opened_on"]
    if day.isoformat() < last:
        raise MaternityError("The case cannot close before its last visit.")
    db.execute("UPDATE wasting_cases SET outcome = ?, closed_on = ? WHERE id = ? AND clinic_id = ?", (outcome, day.isoformat(), case_id, cid))
    audit.log(db, cid, user["id"], "wasting.close", "wasting_case", case_id, outcome)


def strike_visit(db, clinic, user, visit_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_sign(user):
        raise MaternityError("Only a dentist or a manager can strike out a visit.")
    row = db.execute("SELECT * FROM wasting_visits WHERE id = ? AND clinic_id = ?", (visit_id, cid)).fetchone() if _is_id(visit_id) else None
    if not row or row["void_reason"]:
        raise MaternityError("That visit was not found.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise MaternityError("Pick why it is struck out, from the list.")
    db.execute("UPDATE wasting_visits SET void_reason = ?, voided_at = ? WHERE id = ? AND clinic_id = ?", (reason, today.isoformat(), visit_id, cid))
    audit.log(db, cid, user["id"], "wasting.visit_strike", "wasting_case", row["case_id"], reason)


def strike_case(db, clinic, user, case_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_sign(user):
        raise MaternityError("Only a dentist or a manager can strike out a case.")
    _case(db, cid, case_id)
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise MaternityError("Pick why it is struck out, from the list.")
    db.execute("UPDATE wasting_cases SET void_reason = ?, voided_at = ? WHERE id = ? AND clinic_id = ?", (reason, today.isoformat(), case_id, cid))
    audit.log(db, cid, user["id"], "wasting.strike", "wasting_case", case_id, reason)


def _show(db, cid, case, today):
    c = dict(case)
    visits = _visits(db, cid, case["id"])
    standing = [v for v in visits if not v["void_reason"]]
    for v in visits:
        v["category"] = classify(v["muac_mm"], v["whz"], v["oedema"])
        v["well"] = well(v)
    c["visits"] = visits
    c["last"] = standing[-1] if standing else None
    c["days_since"] = (today - parse_date(standing[-1]["seen_on"])).days if standing else None
    c["ready"] = recovered(visits)
    c["rutf"] = sum(v["rutf_sachets"] for v in standing)
    return c


def for_patient(db, clinic, pid, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    rows = db.execute("SELECT * FROM wasting_cases WHERE clinic_id = ? AND patient_id = ? ORDER BY (void_reason = '') DESC, opened_on DESC, id DESC", (cid, pid))
    cases = [_show(db, cid, c, today) for c in rows]
    return {"cases": cases, "open": next((c for c in cases if not c["outcome"] and not c["void_reason"]), None)}


def board(db, clinic, now=None):
    """Open cases, the longest since a visit first."""
    cid, today = clinic["id"], _today(clinic, now)
    rows = db.execute("""SELECT c.*, p.first_name, p.last_name FROM wasting_cases c JOIN patients p ON p.id = c.patient_id AND p.clinic_id = c.clinic_id
                         WHERE c.clinic_id = ? AND c.outcome = '' AND c.void_reason = ''""", (cid,))
    out = [dict(_show(db, cid, c, today), name=f"{c['first_name']} {c['last_name']}") for c in rows]
    out.sort(key=lambda c: (-(c["days_since"] or 0), c["id"]))
    return out


def report(db, clinic, start, end):
    """Cases opened between two dates (at most two years apart) by category and care, and cases closed in them by outcome, with the share of closed
    cases that recovered."""
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise MaternityError("Give both dates as 2026-12-31.")
    if last < first:
        raise MaternityError("The end date must not be before the start date.")
    if (last - first).days > 731:
        raise MaternityError("Pick at most two years.")
    cid, span = clinic["id"], (first.isoformat(), last.isoformat())
    opened = db.execute("SELECT category, care FROM wasting_cases WHERE clinic_id = ? AND void_reason = '' AND opened_on BETWEEN ? AND ?", (cid,) + span).fetchall()
    closed = db.execute("SELECT outcome FROM wasting_cases WHERE clinic_id = ? AND void_reason = '' AND closed_on BETWEEN ? AND ?", (cid,) + span).fetchall()
    outcomes = {k: sum(1 for r in closed if r["outcome"] == k) for k in OUTCOMES}
    return {"opened": len(opened), "categories": {k: sum(1 for r in opened if r["category"] == k) for k in CATEGORIES},
            "care": {k: sum(1 for r in opened if r["care"] == k) for k in CARE}, "closed": len(closed), "outcomes": outcomes,
            "recovered_share": round(100 * outcomes["recovered"] / len(closed)) if closed else None}
