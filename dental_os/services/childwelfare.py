"""Child welfare visits (version 0.125). At a child welfare (under-five) clinic a child is weighed and measured: weight, length or height, and for a
child of 6 to 59 months the mid-upper arm circumference (MUAC); whether there is bilateral pitting oedema; and whether vitamin A or a deworming
dose was given. Each visit shows the change in weight since the last one.

A visit is marked when a WHO criterion for severe acute malnutrition in children 6 to 59 months is met: a MUAC below 115 mm, or bilateral pitting
oedema (which WHO says should be referred for full assessment). Weight-for-height needs the WHO growth tables, which are not built in yet. The mark is a
prompt; what to do is the clinician's decision.
Audit entries say what happened and whether the visit was marked, never a measurement or a note."""
from datetime import date, timedelta

from . import audit, patients as P, permissions
from .maternity import STRIKE_REASONS, MaternityError, _date, _is_id, _note, _today, _whole

UNDER_FIVE_DAYS = 5 * 365 + 1
MUAC_FROM_DAYS, MUAC_TO_DAYS = 6 * 30, 60 * 30 - 1     # 6 to 59 months, a month counted as 30 days as in 0.117
SAM_MUAC_MM = 115
MARK_WORDS = {"muac": "Arm measurement below 115 mm", "oedema": "Oedema in both feet"}


def _child(db, clinic, pid):
    person = P.get(db, clinic["id"], pid) if _is_id(pid) else None
    if not person:
        raise MaternityError("That person was not found.")
    if person["anonymised_on"]:
        raise MaternityError("That person has been anonymised.")
    try:
        born = date.fromisoformat((person["dob"] or "")[:10])
    except ValueError:
        born = None
    if not born:
        raise MaternityError("Give this child's date of birth on the record first.")
    return born


def marks_of(row):
    out = []
    if row["muac_mm"] is not None and row["muac_mm"] < SAM_MUAC_MM:
        out.append("muac")
    if row["oedema"]:
        out.append("oedema")
    return out


def _flag(value, words):
    if not isinstance(value, bool):
        raise MaternityError(words)
    return 1 if value else 0


def record(db, clinic, user, pid, seen_on=None, weight_g=None, length_mm=None, muac_mm=None, oedema=False, vitamin_a=False, deworming=False,
           note="", now=None):
    """Record one child welfare visit for a child under five. Returns its id."""
    cid, today = clinic["id"], _today(clinic, now)
    born = _child(db, clinic, pid)
    day = today if seen_on in (None, "") else _date(seen_on)
    if day > today:
        raise MaternityError("The date cannot be in the future.")
    if day < born:
        raise MaternityError("The date cannot be before the birth.")
    age = (day - born).days
    if age >= UNDER_FIVE_DAYS:
        raise MaternityError("Child welfare visits are for children under five.")
    if weight_g is not None and not _whole(weight_g, 300, 40000):
        raise MaternityError("Give the weight as a whole number of grams from 300 to 40000.")
    if length_mm is not None and not _whole(length_mm, 300, 1300):
        raise MaternityError("Give the length or height as a whole number of millimetres from 300 to 1300.")
    if muac_mm is not None:
        if not MUAC_FROM_DAYS <= age <= MUAC_TO_DAYS:
            raise MaternityError("The arm measurement (MUAC) is for children of 6 to 59 months.")
        if not _whole(muac_mm, 50, 250):
            raise MaternityError("Give the arm measurement (MUAC) as a whole number of millimetres from 50 to 250.")
    flags = (_flag(oedema, "Say yes or no for oedema."), _flag(vitamin_a, "Say yes or no for vitamin A."), _flag(deworming, "Say yes or no for deworming."))
    if weight_g is None and length_mm is None and muac_mm is None and not any(flags):
        raise MaternityError("Record at least one measurement or what was given.")
    text = _note(note, 300)
    vid = db.execute("""INSERT INTO cwc_visits(clinic_id, patient_id, seen_on, age_days, weight_g, length_mm, muac_mm, oedema, vitamin_a, deworming, note,
                        recorded_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, pid, day.isoformat(), age, weight_g, length_mm, muac_mm, *flags, text, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "cwc.visit", "cwc_visit", vid, "sam" if marks_of({"muac_mm": muac_mm, "oedema": flags[0]}) else "ok")
    return vid


def strike(db, clinic, user, visit_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    row = db.execute("SELECT * FROM cwc_visits WHERE id = ? AND clinic_id = ?", (visit_id, cid)).fetchone() if _is_id(visit_id) else None
    if not row:
        raise MaternityError("That visit was not found.")
    if row["void_reason"]:
        raise MaternityError("That visit is already struck out.")
    if row["recorded_by"] != user["id"] and not permissions.can_sign(user):
        raise MaternityError("Only the person who recorded it, a dentist or a manager can strike it out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise MaternityError("Pick why it is struck out, from the list.")
    n = db.execute("UPDATE cwc_visits SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ? AND void_reason = ''",
                   (reason, today.isoformat(), user["id"], visit_id, cid)).rowcount
    if n != 1:
        raise MaternityError("That visit has just changed. Look at it again.")
    audit.log(db, cid, user["id"], "cwc.strike", "cwc_visit", visit_id, reason)


# ----------------------------------------------------------------------------------------------------------------------------- what to show
def age_text(days):
    if days < 60:
        return f"{days // 7} wk"
    if days < 730:
        return f"{days // 30} m"
    return f"{days // 365} y {(days % 365) // 30} m"


def for_child(db, clinic, pid, now=None):
    """A child's visits, newest first, each with its marks and the weight change since the visit before (standing visits only)."""
    cid, today = clinic["id"], _today(clinic, now)
    visits = [dict(v) for v in db.execute("SELECT * FROM cwc_visits WHERE clinic_id = ? AND patient_id = ? ORDER BY seen_on, id", (cid, pid))]
    last_w = None
    for v in visits:
        v["marks"] = marks_of(v)
        v["age"] = age_text(v["age_days"])
        v["change_g"] = None
        if not v["void_reason"] and v["weight_g"] is not None:
            if last_w is not None:
                v["change_g"] = v["weight_g"] - last_w
            last_w = v["weight_g"]
    visits.reverse()
    kept = [v for v in visits if not v["void_reason"]]
    person = P.get(db, cid, pid)
    try:
        born = date.fromisoformat((person["dob"] or "")[:10]) if person else None
    except ValueError:
        born = None
    age = (today - born).days if born else None
    return {"visits": visits, "latest": kept[0] if kept else None, "age": age_text(age) if age is not None and age >= 0 else None,
            "under_five": age is not None and 0 <= age < UNDER_FIVE_DAYS,
            "muac_age": age is not None and MUAC_FROM_DAYS <= age <= MUAC_TO_DAYS}


def marked(db, clinic, days=30, now=None):
    """Children whose latest standing visit, within the last `days` days, met a severe acute malnutrition criterion. Most recent first."""
    cid, today = clinic["id"], _today(clinic, now)
    since = (today - timedelta(days=days)).isoformat()
    rows = []
    for v in db.execute("""SELECT v.*, p.first_name, p.last_name FROM cwc_visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                           WHERE v.clinic_id = ? AND v.void_reason = '' AND p.anonymised_on IS NULL AND v.seen_on >= ?
                           AND NOT EXISTS (SELECT 1 FROM cwc_visits w WHERE w.clinic_id = v.clinic_id AND w.patient_id = v.patient_id AND w.void_reason = ''
                                           AND (w.seen_on > v.seen_on OR (w.seen_on = v.seen_on AND w.id > v.id)))
                           ORDER BY v.seen_on DESC, v.id DESC""", (cid, since)).fetchall():
        m = marks_of(v)
        if m:
            rows.append({**dict(v), "marks": m, "name": f"{v['first_name']} {v['last_name']}", "age": age_text(v["age_days"])})
    return {"rows": rows, "since": since}


def counts(db, cid, start, end):
    """For the Mother and child summary: visits, children seen, visits marked, vitamin A and deworming doses given, in the dates."""
    r = db.execute("""SELECT COUNT(*), COUNT(DISTINCT patient_id), SUM(CASE WHEN (muac_mm IS NOT NULL AND muac_mm < ?) OR oedema = 1 THEN 1 ELSE 0 END),
                             SUM(vitamin_a), SUM(deworming) FROM cwc_visits WHERE clinic_id = ? AND void_reason = '' AND seen_on BETWEEN ? AND ?""",
                   (SAM_MUAC_MM, cid, start, end)).fetchone()
    return {"visits": r[0], "children": r[1], "marked": r[2] or 0, "vitamin_a": r[3] or 0, "deworming": r[4] or 0}
