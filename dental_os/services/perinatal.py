"""Perinatal death review (version 0.146). A stillbirth recorded with a delivery (0.116), or a baby's death in the first 28 days of life recorded in
the death register (0.142), is reviewed once at a review meeting, as maternal deaths are (0.144). The review records:

- the date of the meeting and a short summary;
- when the baby died: before labour (antepartum) or during labour (intrapartum) for a stillbirth, after birth (neonatal) for a newborn;
- the cause group and the mother's condition from the WHO application of ICD-10 to deaths during the perinatal period (ICD-PM, WHO 2016), as
  listed in Applying the international classification of diseases to perinatal mortality data, South Africa (Bulletin of the World Health
  Organization 2018, PMC6249699, table 2): antepartum A1 to A6, intrapartum I1 to I7, neonatal N1 to N11, and the mother's condition M1 to M5.
  The group has to belong to the timing;
- the three delays (Thaddeus and Maine, 1994), whether the death was avoidable, the factors that contributed, and the actions agreed.

A newborn's death in the first 28 days is reviewed here, so the maternal death review list (0.144) no longer lists a death whose only mark is that
one. Audit entries say what happened and the cause group, never the summary, factors or an action's words."""
from datetime import date

from . import audit, permissions
from .deathreview import ACTION_MAX, ACTION_STATES, ANSWERS, DATE_HELP, DELAYS, FACTORS_MAX, OWNER_MAX, SUMMARY_MAX, _answer, _date, _today
from .deaths import DeathError, _is_id, _text, marks_of
from .maternity import STRIKE_REASONS

TIMINGS = {"antepartum": "Before labour (antepartum)", "intrapartum": "During labour (intrapartum)", "neonatal": "After birth, in the first 28 days"}
ICD_PM = {
    "A1": "Congenital malformations, deformations and chromosomal abnormalities", "A2": "Infection", "A3": "Antepartum hypoxia",
    "A4": "Other specified antepartum disorder", "A5": "Disorders related to fetal growth", "A6": "Fetal death of unspecified cause",
    "I1": "Congenital malformations, deformations and chromosomal abnormalities", "I2": "Birth trauma", "I3": "Acute intrapartum event",
    "I4": "Infection", "I5": "Other specified intrapartum disorder", "I6": "Disorders related to fetal growth",
    "I7": "Intrapartum death of unspecified cause",
    "N1": "Congenital malformations, deformations and chromosomal abnormalities", "N2": "Disorders related to fetal growth", "N3": "Birth trauma",
    "N4": "Complications of intrapartum events", "N5": "Convulsions and disorders of cerebral status", "N6": "Infection",
    "N7": "Respiratory and cardiovascular disorders", "N8": "Other neonatal conditions", "N9": "Low birth weight and prematurity",
    "N10": "Miscellaneous", "N11": "Neonatal death of unspecified cause"}
LETTER = {"antepartum": "A", "intrapartum": "I", "neonatal": "N"}
MATERNAL = {"M1": "Complications of placenta, cord and membranes", "M2": "Maternal complications of pregnancy",
            "M3": "Other complications of labour and delivery", "M4": "Maternal medical and surgical conditions", "M5": "No maternal condition"}


def _stillbirth(db, cid, birth_id):
    row = db.execute("""SELECT b.*, d.delivered_at FROM births b JOIN deliveries d ON d.id = b.delivery_id AND d.clinic_id = b.clinic_id
                        WHERE b.id = ? AND b.clinic_id = ?""", (birth_id, cid)).fetchone() if _is_id(birth_id) else None
    if not row or row["outcome"] != "stillbirth":
        raise DeathError("That stillbirth was not found.")
    return row


def _neonatal(db, cid, death_id):
    row = db.execute("SELECT * FROM deaths WHERE id = ? AND clinic_id = ? AND void_reason = ''", (death_id, cid)).fetchone() if _is_id(death_id) else None
    if not row or "neonatal" not in marks_of(row):
        raise DeathError("That newborn death was not found.")
    return row


def add_review(db, clinic, user, summary, timing, icd_pm, maternal, avoidable, delays, birth_id=None, death_id=None, reviewed_on=None, factors="",
               now=None):
    """Review a stillbirth (birth_id) or a newborn death (death_id). Returns the review's id."""
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_sign(user):
        raise DeathError("Only a dentist or a manager can record a perinatal death review.")
    if (birth_id is None) == (death_id is None):
        raise DeathError("Review one stillbirth or one newborn death.")
    if birth_id is not None:
        what = _stillbirth(db, cid, birth_id)
        happened = date.fromisoformat(what["delivered_at"][:10])
        taken = db.execute("SELECT 1 FROM perinatal_reviews WHERE clinic_id = ? AND birth_id = ? AND void_reason = ''", (cid, birth_id)).fetchone()
    else:
        what = _neonatal(db, cid, death_id)
        happened = date.fromisoformat(what["died_at"][:10])
        taken = db.execute("SELECT 1 FROM perinatal_reviews WHERE clinic_id = ? AND death_id = ? AND void_reason = ''", (cid, death_id)).fetchone()
    if taken:
        raise DeathError("This death has already been reviewed. Strike the review out first if it is wrong.")
    day = today if reviewed_on in (None, "") else _date(reviewed_on)
    if day > today:
        raise DeathError("The date cannot be in the future.")
    if day < happened:
        raise DeathError("The review cannot be before the death.")
    text = _text(summary, SUMMARY_MAX, "Keep the summary to 1000 characters or fewer.")
    if not text:
        raise DeathError("Give a short summary of what happened.")
    if not isinstance(timing, str) or timing not in TIMINGS:
        raise DeathError("Pick when the baby died, from the list.")
    if (death_id is not None) != (timing == "neonatal"):
        raise DeathError("A stillbirth died before or during labour; a newborn death is after birth.")
    if not isinstance(icd_pm, str) or icd_pm not in ICD_PM:
        raise DeathError("Pick the cause group, from the list.")
    if not icd_pm.startswith(LETTER[timing]):
        raise DeathError("Pick a cause group for the time the baby died.")
    if not isinstance(maternal, str) or maternal not in MATERNAL:
        raise DeathError("Pick the mother's condition, from the list.")
    avoidable = _answer(avoidable, "Say whether the death was avoidable, from the list.")
    if not isinstance(delays, dict) or set(delays) != set(DELAYS):
        raise DeathError("Answer each of the three delays.")
    answers = {k: _answer(delays[k], "Answer each of the three delays, from the list.") for k in DELAYS}
    more = _text(factors, FACTORS_MAX, "Keep the factors to 500 characters or fewer.")
    rid = db.execute("""INSERT INTO perinatal_reviews(clinic_id, birth_id, death_id, reviewed_on, summary, timing, icd_pm, maternal_condition, delay_seeking,
                        delay_reaching, delay_receiving, avoidable, factors, recorded_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, birth_id, death_id, day.isoformat(), text, timing, icd_pm, maternal, answers["delay_seeking"], answers["delay_reaching"],
                      answers["delay_receiving"], avoidable, more, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "perinatal_review.record", "perinatal_review", rid, icd_pm)
    return rid


def _review(db, cid, review_id):
    row = db.execute("SELECT * FROM perinatal_reviews WHERE id = ? AND clinic_id = ?", (review_id, cid)).fetchone() if _is_id(review_id) else None
    if not row or row["void_reason"]:
        raise DeathError("That review was not found.")
    return row


def strike_review(db, clinic, user, review_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_sign(user):
        raise DeathError("Only a dentist or a manager can strike out a perinatal death review.")
    _review(db, cid, review_id)
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise DeathError("Pick why it is struck out, from the list.")
    db.execute("UPDATE perinatal_reviews SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ?",
               (reason, today.isoformat(), user["id"], review_id, cid))
    audit.log(db, cid, user["id"], "perinatal_review.strike", "perinatal_review", review_id, reason)


def add_action(db, clinic, user, review_id, action, owner, due_on, now=None):
    cid = clinic["id"]
    if not permissions.can_sign(user):
        raise DeathError("Only a dentist or a manager can add an action.")
    row = _review(db, cid, review_id)
    what = _text(action, ACTION_MAX, "Keep the action to 200 characters or fewer.")
    who = _text(owner, OWNER_MAX, "Keep who owns it to 100 characters or fewer.")
    if not what:
        raise DeathError("Say what is to be done.")
    if not who:
        raise DeathError("Say who owns the action.")
    due = _date(due_on)
    if due < date.fromisoformat(row["reviewed_on"]):
        raise DeathError("The due date cannot be before the review.")
    aid = db.execute("INSERT INTO perinatal_review_actions(clinic_id, review_id, action, owner, due_on, created_by) VALUES (?,?,?,?,?,?)",
                     (cid, review_id, what, who, due.isoformat(), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "perinatal_review.action", "perinatal_review_action", aid, "")
    return aid


def close_action(db, clinic, user, action_id, status, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_sign(user):
        raise DeathError("Only a dentist or a manager can close an action.")
    row = db.execute("SELECT * FROM perinatal_review_actions WHERE id = ? AND clinic_id = ?", (action_id, cid)).fetchone() if _is_id(action_id) else None
    if not row:
        raise DeathError("That action was not found.")
    if row["status"] != "open":
        raise DeathError("That action is already closed.")
    if status not in ("done", "dropped"):
        raise DeathError("Mark the action as done or dropped.")
    db.execute("UPDATE perinatal_review_actions SET status = ?, closed_on = ?, closed_by = ? WHERE id = ? AND clinic_id = ?",
               (status, today.isoformat(), user["id"], action_id, cid))
    audit.log(db, cid, user["id"], "perinatal_review.close", "perinatal_review_action", action_id, status)


def _show(db, cid, review, today):
    r = dict(review)
    r["delays"] = [k for k in DELAYS if review[k] == "yes"]
    r["actions"] = [dict(a, overdue=a["status"] == "open" and a["due_on"] < today.isoformat())
                    for a in db.execute("SELECT * FROM perinatal_review_actions WHERE clinic_id = ? AND review_id = ? ORDER BY due_on, id", (cid, review["id"]))]
    return r


def for_case(db, clinic, birth_id=None, death_id=None, now=None):
    """The reviews of one stillbirth or newborn death, the standing one first, and what the case is."""
    cid, today = clinic["id"], _today(clinic, now)
    if birth_id is not None:
        case = _stillbirth(db, cid, birth_id)
        col, key = "birth_id", birth_id
    else:
        case = _neonatal(db, cid, death_id)
        col, key = "death_id", death_id
    rows = [_show(db, cid, r, today) for r in db.execute(f"SELECT * FROM perinatal_reviews WHERE clinic_id = ? AND {col} = ? ORDER BY (void_reason = '') DESC, id DESC",
                                                        (cid, key))]
    standing = [r for r in rows if not r["void_reason"]]
    return {"case": dict(case), "rows": rows, "standing": standing[0] if standing else None}


def worklist(db, clinic, now=None):
    """Stillbirths and newborn deaths with no standing review, oldest first, and the open actions of perinatal reviews, by due date."""
    cid, today = clinic["id"], _today(clinic, now)
    waiting = [dict(r, kind="stillbirth", when=r["delivered_at"], name=f"{r['first_name']} {r['last_name']}")
               for r in db.execute("""SELECT b.*, d.delivered_at, p.first_name, p.last_name FROM births b
                                      JOIN deliveries d ON d.id = b.delivery_id AND d.clinic_id = b.clinic_id
                                      JOIN patients p ON p.id = b.patient_id AND p.clinic_id = b.clinic_id
                                      WHERE b.clinic_id = ? AND b.outcome = 'stillbirth' AND NOT EXISTS (SELECT 1 FROM perinatal_reviews r
                                      WHERE r.clinic_id = b.clinic_id AND r.birth_id = b.id AND r.void_reason = '')""", (cid,))]
    for d in db.execute("""SELECT d.*, p.first_name, p.last_name FROM deaths d JOIN patients p ON p.id = d.patient_id AND p.clinic_id = d.clinic_id
                           WHERE d.clinic_id = ? AND d.void_reason = '' AND d.age_days IS NOT NULL AND d.age_days < 28 AND NOT EXISTS
                           (SELECT 1 FROM perinatal_reviews r WHERE r.clinic_id = d.clinic_id AND r.death_id = d.id AND r.void_reason = '')""", (cid,)):
        waiting.append(dict(d, kind="neonatal", when=d["died_at"], name=f"{d['first_name']} {d['last_name']}"))
    waiting.sort(key=lambda w: (w["when"], w["kind"], w["id"]))
    actions = [dict(a, overdue=a["due_on"] < today.isoformat())
               for a in db.execute("""SELECT a.*, r.birth_id, r.death_id FROM perinatal_review_actions a
                                      JOIN perinatal_reviews r ON r.id = a.review_id AND r.clinic_id = a.clinic_id
                                      WHERE a.clinic_id = ? AND a.status = 'open' AND r.void_reason = '' ORDER BY a.due_on, a.id""", (cid,))]
    return {"waiting": waiting, "actions": actions, "overdue": sum(1 for a in actions if a["overdue"])}


def summary(db, clinic, start, end):
    """Perinatal reviews held between two dates (at most two years apart): by timing, cause group and mother's condition, the delays found, and how
    many deaths were judged avoidable."""
    from .timeutil import parse_date
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise DeathError("Give both dates as 2026-12-31.")
    if last < first:
        raise DeathError("The end date must not be before the start date.")
    if (last - first).days > 731:
        raise DeathError("Pick at most two years.")
    rows = db.execute("SELECT * FROM perinatal_reviews WHERE clinic_id = ? AND void_reason = '' AND reviewed_on BETWEEN ? AND ?",
                      (clinic["id"], first.isoformat(), last.isoformat())).fetchall()
    out = {"reviews": len(rows), "timings": {k: 0 for k in TIMINGS}, "groups": {k: 0 for k in ICD_PM}, "maternal": {k: 0 for k in MATERNAL},
           "delays": {k: 0 for k in DELAYS}, "avoidable": {k: 0 for k in ANSWERS}}
    for r in rows:
        out["timings"][r["timing"]] += 1
        out["groups"][r["icd_pm"]] += 1
        out["maternal"][r["maternal_condition"]] += 1
        out["avoidable"][r["avoidable"]] += 1
        for k in DELAYS:
            if r[k] == "yes":
                out["delays"][k] += 1
    return out
