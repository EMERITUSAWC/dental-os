"""Maternal and perinatal death review (version 0.143). A death in the register (0.141) that is marked for review (a possible maternal or late
maternal death, or a death in the first 28 days of life), or any other death the clinic chooses, is reviewed once at a review meeting. The review
records:

- the date of the meeting and a short summary of what happened, in the team's words;
- for a woman who was pregnant, the cause group of the WHO application of ICD-10 to deaths during pregnancy, childbirth and the puerperium
  (ICD-MM, WHO 2012): direct deaths 1 pregnancy with abortive outcome, 2 hypertensive disorders, 3 obstetric haemorrhage, 4 pregnancy-related
  infection, 5 other obstetric complications, 6 unanticipated complications of management; 7 indirect (non-obstetric complications);
  8 unknown or undetermined; 9 coincidental (a death in pregnancy that is not a maternal death). The group is required for a death marked as a
  possible maternal or late maternal death;
- the three delays (Thaddeus and Maine, "Too far to walk", 1994): in deciding to seek care, in reaching care, and in receiving adequate care;
- whether the death was avoidable, and the factors that contributed;
- the actions agreed, each with who owns it and when it is due, closed as done or dropped.

The review list shows every death marked for review that has no review yet, and every open action, overdue ones first. From 0.145 a death whose
only mark is a death in the first 28 days of life is listed for the perinatal death review instead.
Audit entries say what happened, never the summary, factors or an action's words."""
from datetime import date

from . import audit, permissions
from .deaths import DeathError, _is_id, _text, marks_of
from .maternity import STRIKE_REASONS
from .timeutil import now_local

ICD_MM = {1: "Pregnancy with abortive outcome", 2: "Hypertensive disorders in pregnancy, childbirth and the puerperium", 3: "Obstetric haemorrhage",
          4: "Pregnancy-related infection", 5: "Other obstetric complications", 6: "Unanticipated complications of management",
          7: "Non-obstetric complications", 8: "Unknown or undetermined", 9: "Coincidental causes"}
ICD_MM_TYPES = {1: "direct", 2: "direct", 3: "direct", 4: "direct", 5: "direct", 6: "direct", 7: "indirect", 8: "unspecified", 9: "coincidental"}
TYPE_WORDS = {"direct": "Direct maternal death", "indirect": "Indirect maternal death", "unspecified": "Unspecified",
              "coincidental": "Death in pregnancy, not a maternal death"}
ANSWERS = {"no": "No", "yes": "Yes", "unknown": "Unknown"}
DELAYS = {"delay_seeking": "Delay in deciding to seek care", "delay_reaching": "Delay in reaching care", "delay_receiving": "Delay in receiving adequate care"}
ACTION_STATES = {"open": "Open", "done": "Done", "dropped": "Dropped"}
SUMMARY_MAX, FACTORS_MAX, ACTION_MAX, OWNER_MAX = 1000, 500, 200, 100
DATE_HELP = "Give the date as 2026-12-31."


def _today(clinic, now):
    return (now or now_local(clinic["timezone"])).date()


def _date(text):
    try:
        day = date.fromisoformat(text) if isinstance(text, str) else None
    except ValueError:
        day = None
    if day is None or day.isoformat() != text:
        raise DeathError(DATE_HELP)
    return day


def _answer(value, message):
    if not isinstance(value, str) or value not in ANSWERS:
        raise DeathError(message)
    return value


def _death(db, cid, death_id):
    row = db.execute("SELECT * FROM deaths WHERE id = ? AND clinic_id = ?", (death_id, cid)).fetchone() if _is_id(death_id) else None
    if not row or row["void_reason"]:
        raise DeathError("That death record was not found.")
    return row


def add_review(db, clinic, user, death_id, summary, avoidable, delays, reviewed_on=None, icd_mm_group=None, factors="", now=None):
    """Record the review of a death. `delays` is {"delay_seeking", "delay_reaching", "delay_receiving"}: no, yes or unknown. Returns its id."""
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_sign(user):
        raise DeathError("Only a dentist or a manager can record a death review.")
    death = _death(db, cid, death_id)
    if db.execute("SELECT 1 FROM death_reviews WHERE clinic_id = ? AND death_id = ? AND void_reason = ''", (cid, death_id)).fetchone():
        raise DeathError("This death has already been reviewed. Strike the review out first if it is wrong.")
    day = today if reviewed_on in (None, "") else _date(reviewed_on)
    if day > today:
        raise DeathError("The date cannot be in the future.")
    if day < date.fromisoformat(death["died_at"][:10]):
        raise DeathError("The review cannot be before the death.")
    text = _text(summary, SUMMARY_MAX, "Keep the summary to 1000 characters or fewer.")
    if not text:
        raise DeathError("Give a short summary of what happened.")
    avoidable = _answer(avoidable, "Say whether the death was avoidable, from the list.")
    if not isinstance(delays, dict) or set(delays) != set(DELAYS):
        raise DeathError("Answer each of the three delays.")
    answers = {k: _answer(delays[k], "Answer each of the three delays, from the list.") for k in DELAYS}
    marks = marks_of(death)
    if icd_mm_group in (None, ""):
        group = None
        if "maternal" in marks or "late_maternal" in marks:
            raise DeathError("Pick the cause group for a maternal death.")
    else:
        if not _is_id(icd_mm_group) or icd_mm_group not in ICD_MM:
            raise DeathError("Pick the cause group, from the list.")
        if death["was_pregnant"] != "yes":
            raise DeathError("The cause group is for a woman who was pregnant.")
        group = icd_mm_group
    more = _text(factors, FACTORS_MAX, "Keep the factors to 500 characters or fewer.")
    rid = db.execute("""INSERT INTO death_reviews(clinic_id, death_id, reviewed_on, summary, icd_mm_group, delay_seeking, delay_reaching, delay_receiving,
                        avoidable, factors, recorded_by) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, death_id, day.isoformat(), text, group, answers["delay_seeking"], answers["delay_reaching"], answers["delay_receiving"],
                      avoidable, more, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "death_review.record", "death_review", rid, avoidable)
    return rid


def strike_review(db, clinic, user, review_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_sign(user):
        raise DeathError("Only a dentist or a manager can strike out a death review.")
    row = db.execute("SELECT * FROM death_reviews WHERE id = ? AND clinic_id = ?", (review_id, cid)).fetchone() if _is_id(review_id) else None
    if not row or row["void_reason"]:
        raise DeathError("That review was not found.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise DeathError("Pick why it is struck out, from the list.")
    db.execute("UPDATE death_reviews SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ?",
               (reason, today.isoformat(), user["id"], review_id, cid))
    audit.log(db, cid, user["id"], "death_review.strike", "death_review", review_id, reason)


def add_action(db, clinic, user, review_id, action, owner, due_on, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_sign(user):
        raise DeathError("Only a dentist or a manager can add an action.")
    row = db.execute("SELECT * FROM death_reviews WHERE id = ? AND clinic_id = ?", (review_id, cid)).fetchone() if _is_id(review_id) else None
    if not row or row["void_reason"]:
        raise DeathError("That review was not found.")
    what = _text(action, ACTION_MAX, "Keep the action to 200 characters or fewer.")
    who = _text(owner, OWNER_MAX, "Keep who owns it to 100 characters or fewer.")
    if not what:
        raise DeathError("Say what is to be done.")
    if not who:
        raise DeathError("Say who owns the action.")
    due = _date(due_on)
    if due < date.fromisoformat(row["reviewed_on"]):
        raise DeathError("The due date cannot be before the review.")
    aid = db.execute("INSERT INTO death_review_actions(clinic_id, review_id, action, owner, due_on, created_by) VALUES (?,?,?,?,?,?)",
                     (cid, review_id, what, who, due.isoformat(), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "death_review.action", "death_review_action", aid, "")
    return aid


def close_action(db, clinic, user, action_id, status, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_sign(user):
        raise DeathError("Only a dentist or a manager can close an action.")
    row = db.execute("SELECT * FROM death_review_actions WHERE id = ? AND clinic_id = ?", (action_id, cid)).fetchone() if _is_id(action_id) else None
    if not row:
        raise DeathError("That action was not found.")
    if row["status"] != "open":
        raise DeathError("That action is already closed.")
    if status not in ("done", "dropped"):
        raise DeathError("Mark the action as done or dropped.")
    db.execute("UPDATE death_review_actions SET status = ?, closed_on = ?, closed_by = ? WHERE id = ? AND clinic_id = ?",
               (status, today.isoformat(), user["id"], action_id, cid))
    audit.log(db, cid, user["id"], "death_review.close", "death_review_action", action_id, status)


def _show(db, cid, review, today):
    r = dict(review)
    r["type"] = ICD_MM_TYPES.get(review["icd_mm_group"]) if review["icd_mm_group"] else None
    r["delays"] = [k for k in DELAYS if review[k] == "yes"]
    r["actions"] = [dict(a, overdue=a["status"] == "open" and a["due_on"] < today.isoformat())
                    for a in db.execute("SELECT * FROM death_review_actions WHERE clinic_id = ? AND review_id = ? ORDER BY due_on, id", (cid, review["id"]))]
    return r


def for_death(db, clinic, death_id, now=None):
    """The reviews of one death, the standing one first."""
    cid, today = clinic["id"], _today(clinic, now)
    rows = [_show(db, cid, r, today) for r in db.execute("SELECT * FROM death_reviews WHERE clinic_id = ? AND death_id = ? ORDER BY (void_reason = '') DESC, id DESC",
                                                        (cid, death_id))]
    standing = [r for r in rows if not r["void_reason"]]
    return {"rows": rows, "standing": standing[0] if standing else None}


def worklist(db, clinic, now=None):
    """Deaths marked for review with no standing review (oldest first), and open actions (overdue first, then by due date)."""
    cid, today = clinic["id"], _today(clinic, now)
    waiting = []
    for d in db.execute("""SELECT d.*, p.first_name, p.last_name FROM deaths d JOIN patients p ON p.id = d.patient_id AND p.clinic_id = d.clinic_id
                           WHERE d.clinic_id = ? AND d.void_reason = '' AND NOT EXISTS (SELECT 1 FROM death_reviews r WHERE r.clinic_id = d.clinic_id
                           AND r.death_id = d.id AND r.void_reason = '') ORDER BY d.died_at, d.id""", (cid,)):
        marks = marks_of(d)
        if [m for m in marks if m != "neonatal"]:          # 0.145: a newborn death is reviewed on the perinatal review list
            waiting.append({**dict(d), "marks": marks, "name": f"{d['first_name']} {d['last_name']}"})
    actions = [dict(a, overdue=a["due_on"] < today.isoformat(), name=f"{a['first_name']} {a['last_name']}")
               for a in db.execute("""SELECT a.*, d.patient_id, p.first_name, p.last_name FROM death_review_actions a
                                      JOIN death_reviews r ON r.id = a.review_id AND r.clinic_id = a.clinic_id
                                      JOIN deaths d ON d.id = r.death_id AND d.clinic_id = r.clinic_id
                                      JOIN patients p ON p.id = d.patient_id AND p.clinic_id = d.clinic_id
                                      WHERE a.clinic_id = ? AND a.status = 'open' AND r.void_reason = '' ORDER BY a.due_on, a.id""", (cid,))]
    return {"waiting": waiting, "actions": actions, "overdue": sum(1 for a in actions if a["overdue"])}


def summary(db, clinic, start, end):
    """Reviews held between two dates (at most two years apart): how many, by cause group and type, the delays found, and how many deaths were
    judged avoidable; with the actions agreed and how many are done."""
    from .timeutil import parse_date
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise DeathError("Give both dates as 2026-12-31.")
    if last < first:
        raise DeathError("The end date must not be before the start date.")
    if (last - first).days > 731:
        raise DeathError("Pick at most two years.")
    rows = db.execute("""SELECT * FROM death_reviews WHERE clinic_id = ? AND void_reason = '' AND reviewed_on BETWEEN ? AND ?""",
                      (clinic["id"], first.isoformat(), last.isoformat())).fetchall()
    groups = {k: 0 for k in ICD_MM}
    types = {k: 0 for k in TYPE_WORDS}
    delays = {k: 0 for k in DELAYS}
    avoidable = {k: 0 for k in ANSWERS}
    for r in rows:
        if r["icd_mm_group"]:
            groups[r["icd_mm_group"]] += 1
            types[ICD_MM_TYPES[r["icd_mm_group"]]] += 1
        for k in DELAYS:
            if r[k] == "yes":
                delays[k] += 1
        avoidable[r["avoidable"]] += 1
    ids = [r["id"] for r in rows]
    acts = db.execute(f"SELECT status FROM death_review_actions WHERE clinic_id = ? AND review_id IN ({','.join('?' * len(ids)) or 'NULL'})",
                      (clinic["id"], *ids)).fetchall() if ids else []
    return {"reviews": len(rows), "groups": groups, "types": types, "delays": delays, "avoidable": avoidable,
            "actions": len(acts), "actions_done": sum(1 for a in acts if a["status"] == "done")}
