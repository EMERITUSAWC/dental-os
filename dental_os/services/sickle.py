"""Sickle cell register (version 0.154): haemoglobin test results, from a newborn screen or a later test, and follow-up reviews for people with
sickle cell disease.

A result is a haemoglobin type picked from a fixed list (HbAA, the two traits, HbSS, HbSC, HbS beta-zero and beta-plus thalassaemia, or another
variant). It is confirmed when two standing tests on different days agree; when standing tests disagree the record shows a conflict until the wrong
one is struck out, and no follow-up is worked out from it.

What is due comes from the 2014 NHLBI Expert Panel Report on sickle cell disease, as summarised by the American Academy of Family Physicians
(Am Fam Physician 2015;92(12):1069-1076). These three apply to sickle cell anaemia, HbSS, as that summary words them:
- oral penicillin from diagnosis to the fifth birthday: 125 mg twice a day under three years, 250 mg twice a day from three;
- transcranial Doppler (TCD) screening every year from the second birthday to at least the sixteenth (the summary says not to screen HbSC or HbS
  beta-plus); a conditional (170 to 199 cm a second) or elevated (200 or more) result means a referral to a specialist about transfusion;
- hydroxyurea offered from nine months.
HbS beta-zero thalassaemia is not counted as sickle cell anaemia here, because the summary names HbSS; that is a point for the clinic's specialist.
A disease result seen on one test only shows that a second test is due to confirm it. Each review keeps penicillin (taking, not taking, stopped),
hydroxyurea (taking, offered, declined, not offered) and any TCD speed. Audit entries say what happened, never a result or a note."""

from datetime import date, timedelta

from . import audit, patients as P, permissions
from .maternity import STRIKE_REASONS, MaternityError, _date, _is_id, _note, _today
from .timeutil import parse_date

RESULTS = {"AA": "HbAA (no sickle gene)", "AS": "HbAS (sickle cell trait)", "AC": "HbAC (haemoglobin C trait)", "SS": "HbSS (sickle cell anaemia)",
           "SC": "HbSC disease", "Sb0": "HbS beta-zero thalassaemia", "Sb+": "HbS beta-plus thalassaemia", "other": "Another haemoglobin variant"}
DISEASE = ("SS", "SC", "Sb0", "Sb+")
TRAIT = ("AS", "AC")
SCA = ("SS",)
METHODS = {"newborn_screen": "Newborn screen (dried blood spot)", "electrophoresis": "Haemoglobin electrophoresis", "hplc": "HPLC",
           "point_of_care": "Point-of-care test"}
STATES = {"none": "No test yet", "single": "One test", "confirmed": "Confirmed", "conflict": "Tests disagree"}
PENICILLIN = {"taking": "Taking penicillin", "not_taking": "Not taking penicillin", "stopped": "Penicillin stopped"}
HYDROXYUREA = {"taking": "Taking hydroxyurea", "offered": "Hydroxyurea offered", "declined": "Hydroxyurea declined", "not_offered": "Hydroxyurea not offered yet"}
TCD_BANDS = {"normal": "Normal (under 170 cm/s)", "conditional": "Conditional (170 to 199 cm/s)", "elevated": "Elevated (200 cm/s or more)"}
DUES = {"confirm": "A second test on another day to confirm the result", "penicillin": "Penicillin twice a day until the fifth birthday",
        "tcd": "Transcranial Doppler screen (yearly from 2 to 16)", "hydroxyurea": "Offer hydroxyurea (from 9 months)",
        "tcd_refer": "Refer to a specialist about the last TCD result", "dob": "Add the date of birth to see what is due"}
PENICILLIN_TO_YEARS, HIGH_DOSE_FROM_YEARS, TCD_FROM_YEARS, TCD_TO_YEARS, HYDROXYUREA_FROM_MONTHS = 5, 3, 2, 16, 9
TCD_EVERY_DAYS, TCD_CONDITIONAL, TCD_ELEVATED, REF_MAX = 365, 170, 200, 40


def years(born, on):
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def months(born, on):
    return (on.year - born.year) * 12 + on.month - born.month - (on.day < born.day)


def band(speed):
    if speed is None:
        return None
    return "elevated" if speed >= TCD_ELEVATED else "conditional" if speed >= TCD_CONDITIONAL else "normal"


def _person(db, cid, pid):
    person = P.get(db, cid, pid) if _is_id(pid) else None
    if not person:
        raise MaternityError("That person was not found.")
    if person["anonymised_on"]:
        raise MaternityError("That person has been anonymised.")
    return person


def _born(person):
    try:
        return date.fromisoformat((person["dob"] or "")[:10])
    except ValueError:
        return None


def _day(text, today, born):
    day = today if text in (None, "") else _date(text)
    if day > today:
        raise MaternityError("The date cannot be in the future.")
    if born and day < born:
        raise MaternityError("The date cannot be before the date of birth.")
    return day


def _tests(db, cid, pid):
    return [dict(t) for t in db.execute("SELECT * FROM sickle_tests WHERE clinic_id = ? AND patient_id = ? ORDER BY tested_on, id", (cid, pid))]


def _reviews(db, cid, pid):
    return [dict(r) for r in db.execute("SELECT * FROM sickle_reviews WHERE clinic_id = ? AND patient_id = ? ORDER BY seen_on, id", (cid, pid))]


def status_of(tests):
    """{'state', 'result'}: the result is the agreed one, or None with no test or when standing tests disagree."""
    standing = [t for t in tests if not t["void_reason"]]
    if not standing:
        return {"state": "none", "result": None}
    if len({t["result"] for t in standing}) > 1:
        return {"state": "conflict", "result": None}
    days = {t["tested_on"] for t in standing}
    return {"state": "confirmed" if len(days) > 1 else "single", "result": standing[0]["result"]}


def add_test(db, clinic, user, pid, method, result, tested_on=None, sample_ref="", now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_clinical(user):
        raise MaternityError("Only clinical staff can record a sickle cell test.")
    person = _person(db, cid, pid)
    if not isinstance(method, str) or method not in METHODS:
        raise MaternityError("Pick how it was tested, from the list.")
    if not isinstance(result, str) or result not in RESULTS:
        raise MaternityError("Pick the result, from the list.")
    day = _day(tested_on, today, _born(person))
    ref = sample_ref.strip() if isinstance(sample_ref, str) else ""
    if len(ref) > REF_MAX:
        raise MaternityError("Keep the sample reference to 40 characters or fewer.")
    if db.execute("SELECT 1 FROM sickle_tests WHERE clinic_id = ? AND patient_id = ? AND tested_on = ? AND method = ? AND void_reason = ''",
                  (cid, pid, day.isoformat(), method)).fetchone():
        raise MaternityError("There is already a test by this method on that day.")
    tid = db.execute("INSERT INTO sickle_tests(clinic_id, patient_id, tested_on, method, result, sample_ref, recorded_by) VALUES (?,?,?,?,?,?,?)",
                     (cid, pid, day.isoformat(), method, result, ref, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "sickle.test", "patient", pid, method)
    return tid


def strike_test(db, clinic, user, test_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_sign(user):
        raise MaternityError("Only a dentist or a manager can strike out a test.")
    row = db.execute("SELECT * FROM sickle_tests WHERE id = ? AND clinic_id = ?", (test_id, cid)).fetchone() if _is_id(test_id) else None
    if not row or row["void_reason"]:
        raise MaternityError("That test was not found.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise MaternityError("Pick why it is struck out, from the list.")
    db.execute("UPDATE sickle_tests SET void_reason = ?, voided_at = ? WHERE id = ? AND clinic_id = ?", (reason, today.isoformat(), test_id, cid))
    audit.log(db, cid, user["id"], "sickle.test_strike", "patient", row["patient_id"], reason)


def add_review(db, clinic, user, pid, penicillin, hydroxyurea, tcd=None, seen_on=None, note="", now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_clinical(user):
        raise MaternityError("Only clinical staff can record a sickle cell review.")
    person = _person(db, cid, pid)
    if status_of(_tests(db, cid, pid))["result"] not in DISEASE:
        raise MaternityError("Reviews are for people whose tests show sickle cell disease.")
    if not isinstance(penicillin, str) or penicillin not in PENICILLIN:
        raise MaternityError("Pick the penicillin, from the list.")
    if not isinstance(hydroxyurea, str) or hydroxyurea not in HYDROXYUREA:
        raise MaternityError("Pick the hydroxyurea, from the list.")
    if tcd in ("", None):
        tcd = None
    elif not _is_id(tcd) or not 0 < tcd <= 400:
        raise MaternityError("Give the TCD speed in cm a second, from 1 to 400, or leave it blank.")
    day = _day(seen_on, today, _born(person))
    note = _note(note, 300)
    if db.execute("SELECT 1 FROM sickle_reviews WHERE clinic_id = ? AND patient_id = ? AND seen_on = ? AND void_reason = ''",
                  (cid, pid, day.isoformat())).fetchone():
        raise MaternityError("There is already a review on that day.")
    rid = db.execute("""INSERT INTO sickle_reviews(clinic_id, patient_id, seen_on, penicillin, hydroxyurea, tcd_cm_s, note, recorded_by)
                        VALUES (?,?,?,?,?,?,?,?)""", (cid, pid, day.isoformat(), penicillin, hydroxyurea, tcd, note, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "sickle.review", "patient", pid, "")
    return rid


def strike_review(db, clinic, user, review_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_sign(user):
        raise MaternityError("Only a dentist or a manager can strike out a review.")
    row = db.execute("SELECT * FROM sickle_reviews WHERE id = ? AND clinic_id = ?", (review_id, cid)).fetchone() if _is_id(review_id) else None
    if not row or row["void_reason"]:
        raise MaternityError("That review was not found.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise MaternityError("Pick why it is struck out, from the list.")
    db.execute("UPDATE sickle_reviews SET void_reason = ?, voided_at = ? WHERE id = ? AND clinic_id = ?", (reason, today.isoformat(), review_id, cid))
    audit.log(db, cid, user["id"], "sickle.review_strike", "patient", row["patient_id"], reason)


def due(born, status, reviews, today):
    """What is due for one person, as a list of keys of DUES, with the penicillin dose in mg where penicillin applies."""
    out, dose = [], None
    result = status["result"]
    if result not in DISEASE:
        return out, dose
    standing = [r for r in reviews if not r["void_reason"]]
    last = standing[-1] if standing else None
    if status["state"] == "single":
        out.append("confirm")
    speeds = [r for r in standing if r["tcd_cm_s"] is not None]
    if speeds and band(speeds[-1]["tcd_cm_s"]) in ("conditional", "elevated"):
        out.append("tcd_refer")
    if result not in SCA:
        return out, dose
    if born is None:
        out.append("dob")
        return out, dose
    age = years(born, today)
    if age < PENICILLIN_TO_YEARS:
        dose = 250 if age >= HIGH_DOSE_FROM_YEARS else 125
        if not last or last["penicillin"] != "taking":
            out.append("penicillin")
    if TCD_FROM_YEARS <= age <= TCD_TO_YEARS and not any((today - parse_date(r["seen_on"])).days < TCD_EVERY_DAYS for r in speeds):
        out.append("tcd")
    if months(born, today) >= HYDROXYUREA_FROM_MONTHS and (not last or last["hydroxyurea"] == "not_offered"):
        out.append("hydroxyurea")
    return out, dose


def _show(db, cid, person, today):
    tests, reviews = _tests(db, cid, person["id"]), _reviews(db, cid, person["id"])
    for r in reviews:
        r["band"] = band(r["tcd_cm_s"])
    status, born = status_of(tests), _born(person)
    dues, dose = due(born, status, reviews, today)
    standing = [r for r in reviews if not r["void_reason"]]
    return {"tests": tests, "reviews": reviews, "status": status, "due": dues, "dose": dose, "last": standing[-1] if standing else None,
            "age": years(born, today) if born else None}


def for_patient(db, clinic, pid, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    person = P.get(db, cid, pid) if _is_id(pid) else None
    if not person:
        raise MaternityError("That person was not found.")
    return _show(db, cid, person, today)


def board(db, clinic, now=None):
    """People whose tests show sickle cell disease or disagree, most due first, with how many carry a trait and how far the three HbSS measures reach."""
    cid, today = clinic["id"], _today(clinic, now)
    people = db.execute("""SELECT DISTINCT p.* FROM patients p JOIN sickle_tests t ON t.patient_id = p.id AND t.clinic_id = p.clinic_id
                           WHERE p.clinic_id = ? AND t.void_reason = '' AND p.anonymised_on IS NULL""", (cid,)).fetchall()
    rows, traits = [], 0
    cover = {"penicillin": [0, 0], "tcd": [0, 0], "hydroxyurea": [0, 0]}
    for p in people:
        s = _show(db, cid, p, today)
        if s["status"]["result"] in TRAIT:
            traits += 1
        if s["status"]["result"] not in DISEASE and s["status"]["state"] != "conflict":
            continue
        rows.append(dict(s, id=p["id"], name=f"{p['first_name']} {p['last_name']}"))
        born = _born(p)
        if s["status"]["result"] in SCA and born:
            age = years(born, today)
            for key, applies in (("penicillin", age < PENICILLIN_TO_YEARS), ("tcd", TCD_FROM_YEARS <= age <= TCD_TO_YEARS),
                                 ("hydroxyurea", months(born, today) >= HYDROXYUREA_FROM_MONTHS)):
                if applies:
                    cover[key][1] += 1
                    cover[key][0] += key not in s["due"]
    rows.sort(key=lambda r: (-len(r["due"]), r["name"], r["id"]))
    return {"rows": rows, "traits": traits, "cover": cover}


def report(db, clinic, start, end):
    """Tests between two dates (at most two years apart) by result and by method, reviews, and reviews with a conditional or elevated TCD."""
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise MaternityError("Give both dates as 2026-12-31.")
    if last < first:
        raise MaternityError("The end date must not be before the start date.")
    if (last - first).days > 731:
        raise MaternityError("Pick at most two years.")
    cid, span = clinic["id"], (first.isoformat(), last.isoformat())
    tests = db.execute("SELECT result, method FROM sickle_tests WHERE clinic_id = ? AND void_reason = '' AND tested_on BETWEEN ? AND ?", (cid,) + span).fetchall()
    reviews = db.execute("SELECT tcd_cm_s FROM sickle_reviews WHERE clinic_id = ? AND void_reason = '' AND seen_on BETWEEN ? AND ?", (cid,) + span).fetchall()
    return {"tests": len(tests), "results": {k: sum(1 for t in tests if t["result"] == k) for k in RESULTS},
            "methods": {k: sum(1 for t in tests if t["method"] == k) for k in METHODS}, "reviews": len(reviews),
            "tcd_high": sum(1 for r in reviews if band(r["tcd_cm_s"]) in ("conditional", "elevated"))}


def recent_start(now_day):
    return (now_day - timedelta(days=365)).isoformat()
