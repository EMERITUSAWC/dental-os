"""Cervical cancer screening register (version 0.149): screening tests, triage, treatment and what is due next for each woman, from WHO's
guideline for screening and treatment of cervical pre-cancer lesions (second edition, 2021).

What is due:
- the first screen from the 30th birthday, or the 25th for a woman on the HIV register (0.148);
- after a negative screen, the next one: 5 years after an HPV DNA test (WHO advises every 5 to 10 years; the register keeps the shorter end),
  3 years after an HPV DNA test for a woman living with HIV (WHO: every 3 to 5 years), and 3 years after VIA or cytology (WHO's interval where
  HPV DNA testing is not yet in use);
- after a positive screen with no negative triage: treatment (screen and treat), or a referral when cancer is suspected;
- after treatment: a retest 12 months later;
- after a positive HPV DNA test and a negative triage test: a retest 24 months later, or 12 months for a woman living with HIV (WHO asks for a
  shorter interval for her and the register uses the post-treatment one);
- after the 50th birthday, nothing more once the last two screens in a row were negative.
These are WHO's 2021 suggestions; a clinic follows its national programme where it differs. Audit entries say what happened, never a result."""

from . import audit, patients as P, permissions
from .maternity import STRIKE_REASONS, MaternityError as CervicalError, _date, _is_id, _today
from .sickle import years
from .tb import add_months
from .timeutil import parse_date

METHODS = {"hpv_dna": "HPV DNA test", "via": "Visual inspection with acetic acid (VIA)", "cytology": "Cytology (Pap smear)"}
RESULTS = {"negative": "Negative", "positive": "Positive", "suspected_cancer": "Suspected cancer"}
TRIAGE = {"negative": "Triage negative", "positive": "Triage positive"}
TREATMENTS = {"thermal_ablation": "Thermal ablation", "cryotherapy": "Cryotherapy", "leep": "Large loop excision (LLETZ or LEEP)",
              "referred": "Referred for treatment elsewhere"}
DUES = {"first": "First screen", "routine": "Next routine screen", "treat": "Treatment after a positive screen",
        "refer": "Referral: cancer suspected", "retest_treated": "Retest 12 months after treatment",
        "retest_triage": "Retest after a positive HPV test with negative triage"}
START_AGE, START_AGE_HIV, STOP_AFTER_AGE = 30, 25, 50
HPV_YEARS, HPV_YEARS_HIV, VIA_YEARS, AFTER_TREATMENT_MONTHS, AFTER_TRIAGE_MONTHS, AFTER_TRIAGE_MONTHS_HIV = 5, 3, 3, 12, 24, 12


def _person(db, cid, pid):
    person = P.get(db, cid, pid) if _is_id(pid) else None
    if not person:
        raise CervicalError("That person was not found.")
    if person["anonymised_on"]:
        raise CervicalError("That person has been anonymised.")
    if person["gender"] == "Male":
        raise CervicalError("This register is for women.")
    return person


def _born(person):
    try:
        return parse_date((person["dob"] or "")[:10])
    except (TypeError, ValueError):
        return None


def _day(text, today):
    day = today if text in (None, "") else _date(text)
    if day > today:
        raise CervicalError("The date cannot be in the future.")
    return day


def _screen(db, cid, sid):
    row = db.execute("SELECT * FROM cervical_screens WHERE id = ? AND clinic_id = ?", (sid, cid)).fetchone() if _is_id(sid) else None
    if not row or row["void_reason"]:
        raise CervicalError("That screen was not found.")
    return row


def living_with_hiv(db, cid, pid):
    return bool(db.execute("SELECT 1 FROM hiv_cases WHERE clinic_id = ? AND patient_id = ? AND void_reason = ''", (cid, pid)).fetchone())


def add_screen(db, clinic, user, pid, method, result, screened_on=None, triage="", now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_clinical(user):
        raise CervicalError("Only clinical staff can record a screen.")
    person = _person(db, cid, pid)
    if not isinstance(method, str) or method not in METHODS:
        raise CervicalError("Pick the screening test, from the list.")
    if not isinstance(result, str) or result not in RESULTS:
        raise CervicalError("Pick the result, from the list.")
    triage = triage or ""
    if triage and (triage not in TRIAGE or method != "hpv_dna" or result != "positive"):
        raise CervicalError("A triage result goes only with a positive HPV DNA test.")
    if result == "suspected_cancer" and method == "hpv_dna":
        raise CervicalError("An HPV DNA test is positive or negative; cancer is suspected on looking at the cervix.")
    day = _day(screened_on, today)
    born = _born(person)
    if born and day < born:
        raise CervicalError("The date cannot be before the date of birth.")
    if db.execute("SELECT 1 FROM cervical_screens WHERE clinic_id = ? AND patient_id = ? AND screened_on = ? AND void_reason = ''",
                  (cid, pid, day.isoformat())).fetchone():
        raise CervicalError("There is already a screen on that day.")
    sid = db.execute("INSERT INTO cervical_screens(clinic_id, patient_id, screened_on, method, result, triage, recorded_by) VALUES (?,?,?,?,?,?,?)",
                     (cid, pid, day.isoformat(), method, result, triage, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "cervical.screen", "patient", pid, method)
    return sid


def treat(db, clinic, user, sid, treatment, treated_on=None, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_clinical(user):
        raise CervicalError("Only clinical staff can record a treatment.")
    row = _screen(db, cid, sid)
    if row["result"] == "negative" or row["triage"] == "negative":
        raise CervicalError("Treatment goes with a positive screen.")
    if row["treated_on"]:
        raise CervicalError("The treatment is already recorded.")
    if not isinstance(treatment, str) or treatment not in TREATMENTS:
        raise CervicalError("Pick the treatment, from the list.")
    day = _day(treated_on, today)
    if day.isoformat() < row["screened_on"]:
        raise CervicalError("The treatment cannot be before the screen.")
    db.execute("UPDATE cervical_screens SET treatment = ?, treated_on = ? WHERE id = ? AND clinic_id = ?", (treatment, day.isoformat(), sid, cid))
    audit.log(db, cid, user["id"], "cervical.treat", "patient", row["patient_id"], treatment)


def strike(db, clinic, user, sid, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_sign(user):
        raise CervicalError("Only a dentist or a manager can strike out a screen.")
    row = _screen(db, cid, sid)
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise CervicalError("Pick why it is struck out, from the list.")
    db.execute("UPDATE cervical_screens SET void_reason = ?, voided_at = ? WHERE id = ? AND clinic_id = ?", (reason, today.isoformat(), sid, cid))
    audit.log(db, cid, user["id"], "cervical.strike", "patient", row["patient_id"], reason)


def due(born, hiv, screens, today):
    """(key of DUES or None, the day it falls due or None) for one woman. None, None means nothing is due now or later."""
    standing = [s for s in screens if not s["void_reason"]]
    if not standing:
        if born is None:
            return None, None
        when = add_months(born, 12 * (START_AGE_HIV if hiv else START_AGE))
        return "first", when
    last = standing[-1]
    last_day = parse_date(last["screened_on"])
    if last["result"] != "negative" and last["triage"] != "negative":
        if last["treated_on"]:
            return "retest_treated", add_months(parse_date(last["treated_on"]), AFTER_TREATMENT_MONTHS)
        return ("refer" if last["result"] == "suspected_cancer" else "treat"), last_day
    if last["triage"] == "negative":
        return "retest_triage", add_months(last_day, AFTER_TRIAGE_MONTHS_HIV if hiv else AFTER_TRIAGE_MONTHS)
    if born and years(born, today) > STOP_AFTER_AGE and len(standing) >= 2 and standing[-2]["result"] == "negative" \
            and standing[-2]["triage"] != "negative" and not standing[-2]["treated_on"]:
        return None, None
    gap = (HPV_YEARS_HIV if hiv else HPV_YEARS) if last["method"] == "hpv_dna" else VIA_YEARS
    return "routine", add_months(last_day, 12 * gap)


def for_patient(db, clinic, pid, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    person = P.get(db, cid, pid) if _is_id(pid) else None
    if not person:
        raise CervicalError("That person was not found.")
    screens = [dict(s) for s in db.execute("SELECT * FROM cervical_screens WHERE clinic_id = ? AND patient_id = ? ORDER BY screened_on, id", (cid, pid))]
    hiv = living_with_hiv(db, cid, pid)
    key, when = due(_born(person), hiv, screens, today)
    return {"screens": screens, "hiv": hiv, "next": key, "next_on": when, "now": bool(key and when and when <= today)}


def board(db, clinic, now=None):
    """Women with something due now, the longest overdue first (people with a date of birth or a screen here, not men), and how many women aged
    30 to 49 had a standing screen in the last five years."""
    cid, today = clinic["id"], _today(clinic, now)
    people = db.execute("""SELECT * FROM patients WHERE clinic_id = ? AND anonymised_on IS NULL AND COALESCE(gender, '') != 'Male'
                           AND (dob IS NOT NULL OR id IN (SELECT patient_id FROM cervical_screens WHERE clinic_id = ?))""", (cid, cid)).fetchall()
    hiv_ids = {r[0] for r in db.execute("SELECT patient_id FROM hiv_cases WHERE clinic_id = ? AND void_reason = ''", (cid,))}
    screens = {}
    for s in db.execute("SELECT * FROM cervical_screens WHERE clinic_id = ? ORDER BY screened_on, id", (cid,)):
        screens.setdefault(s["patient_id"], []).append(dict(s))
    rows, aged, covered = [], 0, 0
    five_ago = add_months(today, -60).isoformat()
    for p in people:
        born = _born(p)
        mine = screens.get(p["id"], [])
        if born and 30 <= years(born, today) <= 49:
            aged += 1
            covered += any(not s["void_reason"] and s["screened_on"] > five_ago for s in mine)
        key, when = due(born, p["id"] in hiv_ids, mine, today)
        if key and when and when <= today:
            rows.append({"id": p["id"], "name": f"{p['first_name']} {p['last_name']}", "due": key, "since": when, "days": (today - when).days,
                         "hiv": p["id"] in hiv_ids})
    rows.sort(key=lambda r: (r["due"] not in ("refer", "treat"), -r["days"], r["name"], r["id"]))
    return {"rows": rows, "aged": aged, "covered": covered}


def report(db, clinic, start, end):
    """Screens between two dates (at most two years apart) by method and result, positives, and positives treated (on any day so far)."""
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise CervicalError("Give both dates as 2026-12-31.")
    if last < first:
        raise CervicalError("The end date must not be before the start date.")
    if (last - first).days > 731:
        raise CervicalError("Pick at most two years.")
    rows = db.execute("SELECT * FROM cervical_screens WHERE clinic_id = ? AND void_reason = '' AND screened_on BETWEEN ? AND ?",
                      (clinic["id"], first.isoformat(), last.isoformat())).fetchall()
    needing = [r for r in rows if r["result"] != "negative" and r["triage"] != "negative"]
    same_day = sum(1 for r in needing if r["treated_on"] == r["screened_on"])
    return {"screens": len(rows), "methods": {k: sum(1 for r in rows if r["method"] == k) for k in METHODS},
            "results": {k: sum(1 for r in rows if r["result"] == k) for k in RESULTS}, "needing": len(needing),
            "treated": sum(1 for r in needing if r["treated_on"]), "same_day": same_day,
            "treatments": {k: sum(1 for r in needing if r["treatment"] == k) for k in TREATMENTS}}
