"""The TB treatment register (version 0.126). A clinician registers a course of TB treatment for a person: the date treatment started, the site of
the disease (pulmonary: the lung itself; extrapulmonary: organs other than the lungs), whether a test confirmed it, the history of TB treatment
before (new, or previously treated: relapse, after failure, after loss to follow-up, other), and HIV status. Bacteriological tests are recorded on
the case (microscopy, molecular, culture; the urine LF-LAM test only for a person living with HIV). The case is closed with one outcome from the
WHO list. The clinic sees every open case and a cohort report of outcomes by the dates the cases were registered.

Definitions follow the MSF Tuberculosis guideline (chapter 7, and table 17.6 adapted from the WHO expert consultation on treatment outcome
definitions, 2020):
- a confirmed case has a positive bacteriological test (molecular test, microscopy or culture), or a positive LF-LAM in a person living with HIV;
- new: never treated for TB, or TB drugs for less than one month; previously treated: one month or more;
- cured: bacteriologically confirmed pulmonary TB, treatment completed, with evidence of bacteriological response. Here that means a negative test
  after treatment started and no positive test after it;
- treatment completed: completed treatment, and the outcome does not meet the definition of cured;
- treatment failed: the regimen had to be permanently stopped or changed to a new one;
- died: died for any reason after diagnosis;
- lost to follow-up: treatment interrupted for at least 2 consecutive months, so the outcome date is at least 2 months after the start;
- not evaluated: no outcome assigned, for example moved to another treatment unit.
Treatment success is cured plus completed.

0.127, the treatment card: each day a dose is taken is recorded on the open case, with how it was taken (seen by a health worker, by a treatment
supporter, on video, or taken alone). The register shows the last dose, how many doses are recorded in the last 28 days, and marks a case where
2 months have passed since the last dose (or since the start, with no dose recorded) as possibly lost to follow-up. The mark is a prompt to trace
the person; the outcome stays the clinician's to record.

0.128, contact tracing, following the MSF Tuberculosis guideline 16.5 (household contacts): a household contact shared the same enclosed living
space as the person with TB. Each contact is recorded with a name and age, then screened (no signs of TB, signs and referred for assessment, or
active TB), and TB preventive treatment is recorded as started, completed, declined, not possible (contraindicated) or not given. Children under 5
should receive preventive treatment once active TB is excluded, whatever their HIV and BCG status, so a screened child under 5 with no
preventive treatment recorded is marked as due. A child under 5 who cannot take it (declined or contraindicated) should be watched closely for a
year, so the list shows the date that year ends. For older contacts preventive treatment is an option, and the page leaves it to the clinician.
Contact names are other people's details: anonymising the person with TB clears them, and the activity log never holds them.

HIV status is kept on the case, never in the activity log. Audit entries say what happened and a code (the site, the test kind, the outcome),
never a test result, the HIV status or a note."""
import calendar
from datetime import date, timedelta

from . import audit, patients as P, permissions
from .maternity import STRIKE_REASONS, MaternityError as TBError, _date, _is_id, _note, _today

SITES = {"pulmonary": "Pulmonary", "extrapulmonary": "Extrapulmonary"}
HISTORY = {"new": "New (never treated, or TB drugs for less than one month)", "relapse": "Relapse (last outcome cured or completed)",
           "after_failure": "Treatment after failure", "after_lost": "Treatment after loss to follow-up",
           "other_previous": "Other previously treated (last outcome unknown)"}
HIV = {"positive": "Living with HIV", "negative": "HIV negative", "unknown": "HIV status not known"}
TESTS = {"microscopy": "Microscopy", "molecular": "Molecular test", "culture": "Culture", "lf_lam": "Urine LF-LAM"}
RESULTS = {"positive": "Positive", "negative": "Negative"}
HOW = {"staff": "Seen by a health worker", "supporter": "Seen by a treatment supporter", "video": "Seen on video", "self": "Taken alone"}
SCREENS = {"no_signs": "No signs of TB", "signs_referred": "Signs of TB, referred for assessment", "active_tb": "Active TB found"}
PREVENTIVE = {"started": "Preventive treatment started", "completed": "Preventive treatment completed", "declined": "Declined",
              "contraindicated": "Not possible (contraindicated)", "not_given": "Not given"}
UNDER_FIVE = 5
OUTCOMES = {"cured": "Cured", "completed": "Treatment completed", "failed": "Treatment failed", "died": "Died", "lost": "Lost to follow-up",
            "not_evaluated": "Not evaluated"}
MAX_START_BACK_DAYS = 3 * 366


def add_months(day, months):
    m = day.month - 1 + months
    y, m = day.year + m // 12, m % 12 + 1
    return date(y, m, min(day.day, calendar.monthrange(y, m)[1]))


def _person(db, clinic, pid):
    person = P.get(db, clinic["id"], pid) if _is_id(pid) else None
    if not person:
        raise TBError("That person was not found.")
    if person["anonymised_on"]:
        raise TBError("That person has been anonymised.")
    return person


def _case(db, cid, case_id):
    row = db.execute("SELECT * FROM tb_cases WHERE id = ? AND clinic_id = ?", (case_id, cid)).fetchone() if _is_id(case_id) else None
    if not row or row["void_reason"]:
        raise TBError("That TB case was not found.")
    return row


def register(db, clinic, user, pid, started_on, site, confirmed, history, hiv="unknown", registered_on=None, note="", now=None):
    """Register a course of TB treatment. Returns the case id."""
    cid, today = clinic["id"], _today(clinic, now)
    person = _person(db, clinic, pid)
    reg = today if registered_on in (None, "") else _date(registered_on)
    start = _date(started_on)
    if reg > today or start > today:
        raise TBError("The date cannot be in the future.")
    if start > reg:
        raise TBError("Treatment cannot start after the case is registered.")
    if (reg - start).days > MAX_START_BACK_DAYS:
        raise TBError("Treatment must have started within three years of registering the case.")
    try:
        born = date.fromisoformat((person["dob"] or "")[:10])
    except ValueError:
        born = None
    if born and start < born:
        raise TBError("The date cannot be before the birth.")
    if site not in SITES:
        raise TBError("Pick the site of the disease, from the list.")
    if not isinstance(confirmed, bool):
        raise TBError("Say whether a test confirmed it.")
    if history not in HISTORY:
        raise TBError("Pick the history of TB treatment before, from the list.")
    if hiv not in HIV:
        raise TBError("Pick the HIV status, from the list.")
    if db.execute("SELECT 1 FROM tb_cases WHERE clinic_id = ? AND patient_id = ? AND outcome = '' AND void_reason = ''", (cid, pid)).fetchone():
        raise TBError("This person already has a TB case without an outcome. Record its outcome first.")
    text = _note(note, 300)
    case_id = db.execute("""INSERT INTO tb_cases(clinic_id, patient_id, registered_on, started_on, site, confirmed, history, hiv, note, recorded_by)
                            VALUES (?,?,?,?,?,?,?,?,?,?)""",
                         (cid, pid, reg.isoformat(), start.isoformat(), site, 1 if confirmed else 0, history, hiv, text, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "tb.register", "tb_case", case_id, site)
    return case_id


def add_test(db, clinic, user, case_id, kind, result, tested_on=None, now=None):
    """Record a bacteriological test on an open case. A positive test on or before the start confirms the case. Returns the test id."""
    cid, today = clinic["id"], _today(clinic, now)
    case = _case(db, cid, case_id)
    if case["outcome"]:
        raise TBError("This case has an outcome. Tests go on an open case.")
    day = today if tested_on in (None, "") else _date(tested_on)
    if day > today:
        raise TBError("The date cannot be in the future.")
    start = date.fromisoformat(case["started_on"])
    if (start - day).days > 90:
        raise TBError("The test must be at most 90 days before treatment started.")
    if kind not in TESTS:
        raise TBError("Pick the kind of test, from the list.")
    if kind == "lf_lam" and case["hiv"] != "positive":
        raise TBError("The urine LF-LAM test counts only for a person living with HIV.")
    if result not in RESULTS:
        raise TBError("Pick the result, positive or negative.")
    tid = db.execute("INSERT INTO tb_tests(clinic_id, case_id, tested_on, kind, result, recorded_by) VALUES (?,?,?,?,?,?)",
                     (cid, case_id, day.isoformat(), kind, result, user["id"])).lastrowid
    if result == "positive" and day <= start and not case["confirmed"]:
        db.execute("UPDATE tb_cases SET confirmed = 1 WHERE id = ? AND clinic_id = ?", (case_id, cid))
        audit.log(db, cid, user["id"], "tb.confirm", "tb_case", case_id, kind)
    audit.log(db, cid, user["id"], "tb.test", "tb_case", case_id, kind)
    return tid


def _tests(db, cid, case_id):
    return [dict(t) for t in db.execute("SELECT * FROM tb_tests WHERE clinic_id = ? AND case_id = ? ORDER BY tested_on, id", (cid, case_id))]


def response(case, tests):
    """Whether the case shows a bacteriological response: a negative test after treatment started and no positive test after it."""
    after = [t for t in tests if not t["void_reason"] and t["tested_on"] > case["started_on"]]
    negs = [t for t in after if t["result"] == "negative"]
    if not negs:
        return False
    last_neg = max((t["tested_on"], t["id"]) for t in negs)
    return not any(t["result"] == "positive" and (t["tested_on"], t["id"]) > last_neg for t in after)


def meets_cured(case, tests):
    return bool(case["confirmed"]) and case["site"] == "pulmonary" and response(case, tests)


def close(db, clinic, user, case_id, outcome, outcome_on=None, now=None):
    """Record the outcome of an open case."""
    cid, today = clinic["id"], _today(clinic, now)
    case = _case(db, cid, case_id)
    if case["outcome"]:
        raise TBError("This case already has an outcome.")
    if outcome not in OUTCOMES:
        raise TBError("Pick the outcome, from the list.")
    day = today if outcome_on in (None, "") else _date(outcome_on)
    if day > today:
        raise TBError("The date cannot be in the future.")
    start = date.fromisoformat(case["started_on"])
    if day < start:
        raise TBError("The outcome cannot be before treatment started.")
    cured = meets_cured(case, _tests(db, cid, case_id))
    if outcome == "cured" and not cured:
        raise TBError("Cured needs pulmonary TB confirmed by a test, a negative test after treatment started and no positive test after it.")
    if outcome == "completed" and cured:
        raise TBError("This case meets the definition of cured. Record it as cured.")
    if outcome == "lost" and day < add_months(start, 2):
        raise TBError("Lost to follow-up means treatment stopped for at least 2 months in a row, so the date is at least 2 months after the start.")
    n = db.execute("UPDATE tb_cases SET outcome = ?, outcome_on = ?, outcome_by = ? WHERE id = ? AND clinic_id = ? AND outcome = '' AND void_reason = ''",
                   (outcome, day.isoformat(), user["id"], case_id, cid)).rowcount
    if n != 1:
        raise TBError("That case has just changed. Look at it again.")
    audit.log(db, cid, user["id"], "tb.outcome", "tb_case", case_id, outcome)


def reopen(db, clinic, user, case_id):
    """Take a wrong outcome off a case (a dentist or a manager). The case is open again."""
    cid = clinic["id"]
    if not permissions.can_sign(user):
        raise TBError("Only a dentist or a manager can take an outcome off.")
    case = _case(db, cid, case_id)
    if not case["outcome"]:
        raise TBError("This case has no outcome.")
    if db.execute("SELECT 1 FROM tb_cases WHERE clinic_id = ? AND patient_id = ? AND outcome = '' AND void_reason = '' AND id != ?",
                  (cid, case["patient_id"], case_id)).fetchone():
        raise TBError("This person has another TB case without an outcome.")
    db.execute("UPDATE tb_cases SET outcome = '', outcome_on = NULL, outcome_by = NULL WHERE id = ? AND clinic_id = ?", (case_id, cid))
    audit.log(db, cid, user["id"], "tb.reopen", "tb_case", case_id, case["outcome"])


def _strike_ok(user, row, reason):
    if row["recorded_by"] != user["id"] and not permissions.can_sign(user):
        raise TBError("Only the person who recorded it, a dentist or a manager can strike it out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise TBError("Pick why it is struck out, from the list.")


def strike_case(db, clinic, user, case_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    case = _case(db, cid, case_id)
    _strike_ok(user, case, reason)
    db.execute("UPDATE tb_cases SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ?",
               (reason, today.isoformat(), user["id"], case_id, cid))
    audit.log(db, cid, user["id"], "tb.strike", "tb_case", case_id, reason)


def strike_test(db, clinic, user, test_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    row = db.execute("SELECT * FROM tb_tests WHERE id = ? AND clinic_id = ?", (test_id, cid)).fetchone() if _is_id(test_id) else None
    if not row or row["void_reason"]:
        raise TBError("That test was not found.")
    case = _case(db, cid, row["case_id"])
    if case["outcome"]:
        raise TBError("This case has an outcome. Take the outcome off first.")
    _strike_ok(user, row, reason)
    db.execute("UPDATE tb_tests SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ?",
               (reason, today.isoformat(), user["id"], test_id, cid))
    audit.log(db, cid, user["id"], "tb.test_strike", "tb_case", row["case_id"], reason)


# ----------------------------------------------------------------------------------------------------------------------------- the treatment card (0.127)
def record_dose(db, clinic, user, case_id, how, given_on=None, now=None):
    """Record that a dose was taken on a day. One standing dose per case per day. Returns the dose id."""
    cid, today = clinic["id"], _today(clinic, now)
    case = _case(db, cid, case_id)
    if case["outcome"]:
        raise TBError("This case has an outcome. Doses go on an open case.")
    day = today if given_on in (None, "") else _date(given_on)
    if day > today:
        raise TBError("The date cannot be in the future.")
    if day.isoformat() < case["started_on"]:
        raise TBError("A dose cannot be before treatment started.")
    if how not in HOW:
        raise TBError("Pick how the dose was taken, from the list.")
    if db.execute("SELECT 1 FROM tb_doses WHERE clinic_id = ? AND case_id = ? AND given_on = ? AND void_reason = ''",
                  (cid, case_id, day.isoformat())).fetchone():
        raise TBError("A dose is already recorded for that day.")
    did = db.execute("INSERT INTO tb_doses(clinic_id, case_id, given_on, how, recorded_by) VALUES (?,?,?,?,?)",
                     (cid, case_id, day.isoformat(), how, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "tb.dose", "tb_case", case_id, how)
    return did


def record_today(db, clinic, user, case_ids, how="staff", now=None):
    """Record today's dose, taken as `how`, for each open case picked on the register. Cases that already have today's dose are skipped.
    Returns how many were recorded."""
    cid, today = clinic["id"], _today(clinic, now)
    if not case_ids:
        raise TBError("Tick at least one person.")
    if how not in HOW:
        raise TBError("Pick how the dose was taken, from the list.")
    done = 0
    for case_id in dict.fromkeys(case_ids):
        case = _case(db, cid, case_id)
        if case["outcome"]:
            raise TBError("This case has an outcome. Doses go on an open case.")
        if db.execute("SELECT 1 FROM tb_doses WHERE clinic_id = ? AND case_id = ? AND given_on = ? AND void_reason = ''",
                      (cid, case_id, today.isoformat())).fetchone():
            continue
        record_dose(db, clinic, user, case_id, how, now=now)
        done += 1
    return done


def strike_dose(db, clinic, user, dose_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    row = db.execute("SELECT * FROM tb_doses WHERE id = ? AND clinic_id = ?", (dose_id, cid)).fetchone() if _is_id(dose_id) else None
    if not row or row["void_reason"]:
        raise TBError("That dose was not found.")
    case = _case(db, cid, row["case_id"])
    if case["outcome"]:
        raise TBError("This case has an outcome. Take the outcome off first.")
    _strike_ok(user, row, reason)
    db.execute("UPDATE tb_doses SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ?",
               (reason, today.isoformat(), user["id"], dose_id, cid))
    audit.log(db, cid, user["id"], "tb.dose_strike", "tb_case", row["case_id"], reason)


def card(db, cid, case, today):
    """The treatment card of a case: its doses (newest first), the last standing dose, doses in the 28 days to today, how many of them a
    health worker, supporter or video saw, and whether 2 months have passed since the last dose (or the start) on an open case."""
    doses = [dict(d) for d in db.execute("SELECT * FROM tb_doses WHERE clinic_id = ? AND case_id = ? ORDER BY given_on DESC, id DESC", (cid, case["id"]))]
    kept = [d for d in doses if not d["void_reason"]]
    last = kept[0]["given_on"] if kept else None
    since = (today - timedelta(days=27)).isoformat()
    recent = [d for d in kept if since <= d["given_on"] <= today.isoformat()]
    ref = date.fromisoformat(last or case["started_on"])
    return {"doses": doses, "last": last, "days_since": (today - date.fromisoformat(last)).days if last else None,
            "in_28": len(recent), "seen_28": sum(1 for d in recent if d["how"] != "self"),
            "possibly_lost": not case["outcome"] and not case["void_reason"] and add_months(ref, 2) <= today}


# ----------------------------------------------------------------------------------------------------------------------------- contact tracing (0.128)
def add_contact(db, clinic, user, case_id, name, age_years, contact_patient_id=None, now=None):
    """Add a household contact to a case. Returns the contact id."""
    cid = clinic["id"]
    case = _case(db, cid, case_id)
    if not isinstance(name, str) or not name.strip():
        raise TBError("Give the contact's name.")
    name = " ".join(name.split())
    if len(name) > 100:
        raise TBError("Keep the name to 100 characters.")
    if isinstance(age_years, bool) or not isinstance(age_years, int) or not 0 <= age_years <= 120:
        raise TBError("Give the age as a whole number of years from 0 to 120.")
    if contact_patient_id is not None:
        other = P.get(db, cid, contact_patient_id) if _is_id(contact_patient_id) else None
        if not other or other["anonymised_on"]:
            raise TBError("That person was not found.")
        if contact_patient_id == case["patient_id"]:
            raise TBError("A person cannot be their own contact.")
    xid = db.execute("INSERT INTO tb_contacts(clinic_id, case_id, name, age_years, contact_patient_id, recorded_by) VALUES (?,?,?,?,?,?)",
                     (cid, case_id, name, age_years, contact_patient_id, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "tb.contact", "tb_case", case_id, "under_5" if age_years < UNDER_FIVE else "5_up")
    return xid


def _contact(db, cid, contact_id):
    row = db.execute("SELECT * FROM tb_contacts WHERE id = ? AND clinic_id = ?", (contact_id, cid)).fetchone() if _is_id(contact_id) else None
    if not row or row["void_reason"]:
        raise TBError("That contact was not found.")
    _case(db, cid, row["case_id"])
    return row


def screen_contact(db, clinic, user, contact_id, screen, screened_on=None, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    row = _contact(db, cid, contact_id)
    if row["screen"]:
        raise TBError("This contact is already screened.")
    if screen not in SCREENS:
        raise TBError("Pick the screening result, from the list.")
    day = today if screened_on in (None, "") else _date(screened_on)
    if day > today:
        raise TBError("The date cannot be in the future.")
    db.execute("UPDATE tb_contacts SET screen = ?, screened_on = ? WHERE id = ? AND clinic_id = ?", (screen, day.isoformat(), contact_id, cid))
    audit.log(db, cid, user["id"], "tb.contact_screen", "tb_case", row["case_id"], screen)


def set_preventive(db, clinic, user, contact_id, preventive, on=None, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    row = _contact(db, cid, contact_id)
    if not row["screen"]:
        raise TBError("Screen the contact first.")
    if preventive not in PREVENTIVE:
        raise TBError("Pick the preventive treatment, from the list.")
    if preventive in ("started", "completed") and row["screen"] != "no_signs":
        raise TBError("Preventive treatment is only for a contact with no signs of TB.")
    if row["preventive"] and not (row["preventive"] == "started" and preventive == "completed"):
        raise TBError("Preventive treatment can only move from started to completed.")
    day = today if on in (None, "") else _date(on)
    if day > today:
        raise TBError("The date cannot be in the future.")
    if day.isoformat() < row["screened_on"]:
        raise TBError("The date cannot be before the screening.")
    db.execute("UPDATE tb_contacts SET preventive = ?, preventive_on = ? WHERE id = ? AND clinic_id = ?", (preventive, day.isoformat(), contact_id, cid))
    audit.log(db, cid, user["id"], "tb.contact_preventive", "tb_case", row["case_id"], preventive)


def strike_contact(db, clinic, user, contact_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    row = _contact(db, cid, contact_id)
    _strike_ok(user, row, reason)
    db.execute("UPDATE tb_contacts SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ?",
               (reason, today.isoformat(), user["id"], contact_id, cid))
    audit.log(db, cid, user["id"], "tb.contact_strike", "tb_case", row["case_id"], reason)


def contact_marks(row, today):
    """What a contact still needs: 'screen' (not screened), 'preventive' (a screened child under 5 with no signs and nothing recorded), or
    'watch' with the date a year after the screening, for a child under 5 who could not take preventive treatment."""
    if row["void_reason"]:
        return None, None
    if not row["screen"]:
        return "screen", None
    if row["age_years"] < UNDER_FIVE and row["screen"] == "no_signs":
        if not row["preventive"]:
            return "preventive", None
        if row["preventive"] in ("declined", "contraindicated", "not_given"):
            until = add_months(date.fromisoformat(row["screened_on"]), 12)
            if until >= today:
                return "watch", until.isoformat()
    return None, None


def contacts(db, cid, case_id, today):
    out = []
    for r in db.execute("SELECT * FROM tb_contacts WHERE clinic_id = ? AND case_id = ? ORDER BY id", (cid, case_id)):
        r = dict(r)
        r["mark"], r["watch_until"] = contact_marks(r, today)
        out.append(r)
    kept = [r for r in out if not r["void_reason"]]
    return {"rows": out, "count": len(kept), "screened": sum(1 for r in kept if r["screen"]),
            "under_5": sum(1 for r in kept if r["age_years"] < UNDER_FIVE),
            "under_5_preventive": sum(1 for r in kept if r["age_years"] < UNDER_FIVE and r["preventive"] in ("started", "completed")),
            "to_do": sum(1 for r in kept if r["mark"] in ("screen", "preventive"))}


# ----------------------------------------------------------------------------------------------------------------------------- what to show
def months_on(start_iso, day):
    start = date.fromisoformat(start_iso)
    n = (day.year - start.year) * 12 + day.month - start.month
    return n - 1 if day.day < start.day else n


def for_patient(db, clinic, pid, now=None):
    """A person's TB cases, newest first, each with its tests and whether it meets the definition of cured."""
    cid, today = clinic["id"], _today(clinic, now)
    out = []
    for c in db.execute("SELECT * FROM tb_cases WHERE clinic_id = ? AND patient_id = ? ORDER BY started_on DESC, id DESC", (cid, pid)):
        c = dict(c)
        c["tests"] = _tests(db, cid, c["id"])
        c["meets_cured"] = meets_cured(c, c["tests"])
        c["months"] = months_on(c["started_on"], today) if not c["outcome"] else None
        c["card"] = card(db, cid, c, today)
        c["contacts"] = contacts(db, cid, c["id"], today)
        out.append(c)
    return {"cases": out, "open": next((c for c in out if not c["outcome"] and not c["void_reason"]), None)}


def board(db, clinic, now=None):
    """Every open case: who, since when, months on treatment, the latest standing test."""
    cid, today = clinic["id"], _today(clinic, now)
    rows = []
    for c in db.execute("""SELECT c.*, p.first_name, p.last_name FROM tb_cases c JOIN patients p ON p.id = c.patient_id AND p.clinic_id = c.clinic_id
                           WHERE c.clinic_id = ? AND c.outcome = '' AND c.void_reason = '' AND p.anonymised_on IS NULL
                           ORDER BY c.started_on, c.id""", (cid,)).fetchall():
        tests = [t for t in _tests(db, cid, c["id"]) if not t["void_reason"]]
        rows.append({**dict(c), "name": f"{c['first_name']} {c['last_name']}", "months": months_on(c["started_on"], today),
                     "latest": tests[-1] if tests else None, "card": card(db, cid, c, today),
                     "contacts": contacts(db, cid, c["id"], today)})
    return {"rows": rows, "possibly_lost": sum(1 for r in rows if r["card"]["possibly_lost"]), "today": today.isoformat()}


def cohort(db, clinic, start, end):
    """Outcomes of the standing cases registered in the dates, with treatment success (cured plus completed) as a share of all of them."""
    a, b = _date(start), _date(end)
    if b < a:
        raise TBError("The end date must not be before the start date.")
    if (b - a).days > 731:
        raise TBError("Pick at most two years.")
    rows = db.execute("SELECT site, confirmed, history, hiv, outcome FROM tb_cases WHERE clinic_id = ? AND void_reason = '' AND registered_on BETWEEN ? AND ?",
                      (clinic["id"], a.isoformat(), b.isoformat())).fetchall()
    out = {"cases": len(rows), "outcomes": {k: 0 for k in OUTCOMES}, "no_outcome": 0, "by_history": {k: 0 for k in HISTORY},
           "pulmonary_confirmed": 0, "pulmonary_unconfirmed": 0, "extrapulmonary": 0, "hiv_positive": 0, "hiv_unknown": 0}
    for r in rows:
        if r["outcome"]:
            out["outcomes"][r["outcome"]] += 1
        else:
            out["no_outcome"] += 1
        out["by_history"][r["history"]] += 1
        if r["site"] == "extrapulmonary":
            out["extrapulmonary"] += 1
        elif r["confirmed"]:
            out["pulmonary_confirmed"] += 1
        else:
            out["pulmonary_unconfirmed"] += 1
        if r["hiv"] == "positive":
            out["hiv_positive"] += 1
        elif r["hiv"] == "unknown":
            out["hiv_unknown"] += 1
    success = out["outcomes"]["cured"] + out["outcomes"]["completed"]
    out["success"] = success
    out["success_pct"] = round(100 * success / len(rows)) if rows else None
    return out
