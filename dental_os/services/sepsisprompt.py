"""A prompt to consider a sepsis screen from a high NEWS2 (version 0.226).

Since 0.189 a sepsis screen can take its NEWS2 from a set of nursing readings, but nothing prompted a screen when a high score was
recorded. A clinic can now set a NEWS2 score from which the sepsis board lists people who may need one. No number is built in: the clinic
sets its own from its policy. For background, the Royal College of Physicians' NEWS2 executive summary (2017) calls a score of 5 or more
"the key trigger threshold for urgent clinical review and action" and says to think sepsis at that score in a person with a known or
suspected infection (its recommendations 22 and 23, read on 21 December 2026), and NICE NG253 uses NEWS2 5 or 6 for moderate risk and 7 or more for high risk in a person with
suspected infection. The prompt is not a diagnosis: whether an infection is suspected is the clinician's judgement.

Who is listed: a person aged 16 or over (the age NG253 covers) on a visit going on, whose latest set of readings on that visit (not struck
out) scores at least the clinic's number, when the visit has no open screen and no screen was made at or after the time of that set. A clinician can mark
a set as not needing a screen, with a reason from a fixed list; a later set with a high score prompts again. Nothing typed is kept, and the
activity log carries only the fixed reason. No web framework here."""
from . import audit, permissions
from .sepsis import MIN_AGE, _age
from .timeutil import now_local, parse_dt

DISMISS_REASONS = {"no_infection": "No infection suspected", "known_cause": "Another cause already known and treated",
                   "end_of_life": "Care at the end of life", "other": "Another reason"}
MAX_SCORE = 20


class PromptError(Exception):
    pass


def threshold(db, cid):
    """The clinic's NEWS2 score from which a screen is prompted, or None when it has set none (no prompt)."""
    row = db.execute("SELECT news2_from FROM sepsis_prompt_settings WHERE clinic_id = ?", (cid,)).fetchone()
    return row["news2_from"] if row else None


def set_threshold(db, clinic, user, text):
    """A manager sets the score (1 to 20), or clears it to turn the prompt off."""
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise PromptError("Only a manager can set when a sepsis screen is prompted.")
    text = text.strip() if isinstance(text, str) else None
    if text is None:
        raise PromptError(f"Give the NEWS2 score as a whole number from 1 to {MAX_SCORE}, or leave it blank for no prompt.")
    if text == "":
        db.execute("DELETE FROM sepsis_prompt_settings WHERE clinic_id = ?", (cid,))
        audit.log(db, cid, user["id"], "sepsis.prompt_rule", "clinic", cid, "off")
        return
    if not (text.isascii() and text.isdigit() and 1 <= int(text) <= MAX_SCORE):
        raise PromptError(f"Give the NEWS2 score as a whole number from 1 to {MAX_SCORE}, or leave it blank for no prompt.")
    n = int(text)
    if db.execute("SELECT 1 FROM sepsis_prompt_settings WHERE clinic_id = ?", (cid,)).fetchone():
        db.execute("UPDATE sepsis_prompt_settings SET news2_from = ?, changed_by = ?, changed_at = datetime('now') WHERE clinic_id = ?", (n, user["id"], cid))
    else:
        db.execute("INSERT INTO sepsis_prompt_settings(clinic_id, news2_from, changed_by) VALUES (?,?,?)", (cid, n, user["id"]))
    audit.log(db, cid, user["id"], "sepsis.prompt_rule", "clinic", cid, str(n))


def prompts(db, clinic, now=None):
    """People who may need a sepsis screen, the highest score first, then the oldest set."""
    cid = clinic["id"]
    now = now or now_local(clinic["timezone"])
    limit = threshold(db, cid)
    if limit is None:
        return []
    rows = db.execute(
        """SELECT o.id AS observation_id, o.visit_id, o.patient_id, o.taken_at, o.news_score, p.first_name, p.last_name, p.dob
           FROM nursing_observations o JOIN visits v ON v.id = o.visit_id AND v.clinic_id = o.clinic_id
           JOIN patients p ON p.id = o.patient_id AND p.clinic_id = o.clinic_id
           WHERE o.clinic_id = ? AND v.status = 'in' AND o.void_reason = '' AND o.news_score >= ?
             AND o.id = (SELECT o2.id FROM nursing_observations o2 WHERE o2.clinic_id = o.clinic_id AND o2.visit_id = o.visit_id
                         AND o2.void_reason = '' ORDER BY o2.taken_at DESC, o2.id DESC LIMIT 1)
             AND NOT EXISTS (SELECT 1 FROM sepsis_screens s WHERE s.clinic_id = o.clinic_id AND s.visit_id = o.visit_id
                             AND (s.screened_at >= o.taken_at OR s.closed_at IS NULL))
             AND NOT EXISTS (SELECT 1 FROM sepsis_prompt_dismissals d WHERE d.observation_id = o.id)
           ORDER BY o.news_score DESC, o.taken_at, o.id""", (cid, limit)).fetchall()
    out = []
    for r in rows:
        if not r["dob"] or _age(r["dob"], parse_dt(r["taken_at"]).date()) < MIN_AGE:
            continue
        out.append({"observation_id": r["observation_id"], "visit_id": r["visit_id"], "patient_id": r["patient_id"],
                    "name": f"{r['first_name']} {r['last_name']}", "taken_at": r["taken_at"], "news2": r["news_score"],
                    "minutes": max(0, int((now - parse_dt(r["taken_at"])).total_seconds() // 60))})
    return out


def dismiss(db, clinic, user, observation_id, reason):
    """A clinician marks a set of readings as not needing a sepsis screen."""
    cid = clinic["id"]
    if not user or not permissions.can_clinical(user):
        raise PromptError("Only clinical staff can mark that a screen is not needed.")
    if reason not in DISMISS_REASONS:
        raise PromptError("Pick why a screen is not needed from the list.")
    ok = isinstance(observation_id, int) and not isinstance(observation_id, bool)
    row = db.execute("SELECT * FROM nursing_observations WHERE id = ? AND clinic_id = ?", (observation_id, cid)).fetchone() if ok else None
    if not row:
        raise PromptError("That set of readings was not found.")
    if db.execute("SELECT 1 FROM sepsis_prompt_dismissals WHERE observation_id = ?", (row["id"],)).fetchone():
        raise PromptError("That set is already marked.")
    db.execute("""INSERT INTO sepsis_prompt_dismissals(clinic_id, observation_id, patient_id, reason, made_by) VALUES (?,?,?,?,?)""",
               (cid, row["id"], row["patient_id"], reason, user["id"]))
    audit.log(db, cid, user["id"], "sepsis.prompt_dismiss", "patient", row["patient_id"], reason)
