"""The WHO Surgical Safety Checklist questions for a theatre case (version 0.182).

The theatre steps (0.87) record when the sign in, time out and sign out checks were done. The WHO checklist (2009) asks set questions at each:

Sign in, before induction of anaesthesia: the person has confirmed identity, site, procedure and consent; the site is marked (or not
applicable); the anaesthesia machine and medication check is complete; the pulse oximeter is on the person and working; does the person have a
known allergy; a difficult airway or aspiration risk; a risk of more than 500 ml blood loss (7 ml/kg in children).

Time out, before skin incision: all team members have introduced themselves by name and role; the person's name, the procedure and where the
incision will be made are confirmed; has antibiotic prophylaxis been given within the last 60 minutes (or not applicable); the surgeon, the
anaesthetist and the nursing team have said what they expect (critical steps, length, blood loss; concerns about the person; sterility and
equipment); is essential imaging displayed (or not applicable).

Sign out, before the person leaves the room: the nurse confirms the name of the procedure; the instrument, sponge and needle counts are complete
(or not applicable); the specimen is labelled (or there is none); any equipment problems are named; the team have said the key concerns for
recovery.

Here a clinician answers a phase's questions and does the step in one go. The questions that must be yes refuse a no: the step waits until it
is put right. The yes or no questions (allergy, airway, blood loss, equipment problems) are kept as answered. An antibiotic given needs its
time, within the 60 minutes before the time out. At the sign out, when surgical counts (0.180) were started on the system they must be
correct or resolved and the answer is yes; when none were started (counts kept on paper, or none needed) yes or not applicable are taken. The steps can still be done without the questions, as before; the theatre report
counts the steps done without them. From 0.225 a clinic can require the questions: then sign in, time out and sign out are done only here.
The audit trail carries no answers."""
from . import audit, permissions, surgicalcounts, theatre as T
from .theatre import TheatreError, _now, _time
from .timeutil import parse_dt, to_str

YES, YES_NA, YES_NO = ("yes",), ("yes", "na"), ("yes", "no")
QUESTIONS = {
    "sign_in": [("identity", "Identity, site, procedure and consent confirmed with the person", YES),
                ("site_marked", "Site marked", YES_NA),
                ("anaesthesia_check", "Anaesthesia machine and medication check complete", YES),
                ("oximeter", "Pulse oximeter on the person and working", YES),
                ("allergy", "Known allergy", YES_NO),
                ("airway", "Difficult airway or aspiration risk", YES_NO),
                ("blood_loss", "Risk of more than 500 ml blood loss (7 ml/kg in children)", YES_NO)],
    "time_out": [("team", "All team members introduced by name and role", YES),
                 ("confirmed", "Name, procedure and incision site confirmed", YES),
                 ("antibiotic", "Antibiotic prophylaxis given within the last 60 minutes", YES_NA),
                 ("surgeon", "Surgeon has said the critical steps, length and expected blood loss", YES),
                 ("anaesthetist", "Anaesthetist has said any concerns about the person", YES),
                 ("nursing", "Nursing team has confirmed sterility and raised any equipment concerns", YES),
                 ("imaging", "Essential imaging displayed", YES_NA)],
    "sign_out": [("procedure", "Name of the procedure confirmed", YES),
                 ("counts", "Instrument, sponge and needle counts complete", YES_NA),
                 ("specimen", "Specimen labelled, with the person's name read aloud", YES_NA),
                 ("equipment", "Equipment problems to be addressed", YES_NO),
                 ("recovery", "Key concerns for recovery said by the team", YES)],
}
PHASES = {"sign_in": "Sign in", "time_out": "Time out", "sign_out": "Sign out"}
ANSWERS = {"yes": "Yes", "no": "No", "na": "Not applicable"}
QUESTION_WORDS = {key: words for phase in QUESTIONS.values() for key, words, _ in phase}
ANTIBIOTIC_MINUTES = 60


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def for_case(db, cid, case_id):
    """{phase: {"row": checklist row, "answers": {key: answer}}} for the phases answered."""
    out = {}
    for r in db.execute("SELECT * FROM theatre_checklists WHERE clinic_id = ? AND case_id = ?", (cid, case_id)):
        out[r["phase"]] = {"row": r, "answers": {a["question"]: a["answer"] for a in db.execute(
            "SELECT question, answer FROM theatre_checklist_answers WHERE checklist_id = ?", (r["id"],))}}
    return out


def answer(db, clinic, user, case_id, phase, answers, antibiotic_at=None, at=None, now=None):
    """Answer one phase's questions and do its step. answers: {question key: "yes" | "no" | "na"}."""
    cid, now = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise TheatreError("Only clinical staff can answer the checklist.")
    if phase not in QUESTIONS:
        raise TheatreError("Pick the checklist phase.")
    case = db.execute("SELECT * FROM theatre_cases WHERE id = ? AND clinic_id = ?", (case_id, cid)).fetchone() if _id(case_id) else None
    if not case:
        raise TheatreError("That case was not found.")
    answers = answers if isinstance(answers, dict) else {}
    clean = {}
    for key, words, allowed in QUESTIONS[phase]:
        a = answers.get(key)
        if a not in ("yes", "no", "na"):
            raise TheatreError("Answer every question.")
        if a not in allowed:
            if allowed == YES:
                raise TheatreError("Stop: one of the checks is not confirmed. Put it right before going on.")
            raise TheatreError("That answer does not fit the question.")
        clean[key] = a
    given = None
    if phase == "time_out":
        when = now if at in (None, "") else _time(at)
        if clean["antibiotic"] == "yes":
            if antibiotic_at in (None, ""):
                raise TheatreError("Give the time the antibiotic was given.")
            given = _time(antibiotic_at)
            minutes = (when - given).total_seconds() / 60
            if minutes < 0:
                raise TheatreError("The antibiotic time cannot be after the time out.")
            if minutes > ANTIBIOTIC_MINUTES:
                raise TheatreError("The antibiotic was given more than 60 minutes before. Give it again or say why with the surgeon before going on.")
    if phase == "sign_out":
        state = surgicalcounts.state(db, cid, case_id)
        if state in surgicalcounts.GATE:
            raise TheatreError(surgicalcounts.GATE[state])
        if state in ("correct", "resolved") and clean["counts"] != "yes":
            raise TheatreError("The surgical counts are complete. Answer yes.")
    if db.execute("SELECT 1 FROM theatre_checklists WHERE clinic_id = ? AND case_id = ? AND phase = ?", (cid, case_id, phase)).fetchone():
        raise TheatreError("This part of the checklist is already answered.")
    getattr(T, phase)(db, clinic, user, case_id, at=at, now=now, checked=True)
    chk = db.execute("""INSERT INTO theatre_checklists(clinic_id, case_id, patient_id, phase, antibiotic_at, answered_by) VALUES (?,?,?,?,?,?)""",
                     (cid, case_id, case["patient_id"], phase, to_str(given) if given else None, user["id"])).lastrowid
    for key, a in clean.items():
        db.execute("INSERT INTO theatre_checklist_answers(clinic_id, checklist_id, question, answer) VALUES (?,?,?,?)", (cid, chk, key, a))
    audit.log(db, cid, user["id"], "theatre.checklist_" + phase, "theatre_case", case_id, "")
    return chk


def report(db, cid, start, end):
    """For cases in the range of days whose step was done: how many had the questions answered, per phase."""
    out = {}
    for phase, column in (("sign_in", "signed_in_at"), ("time_out", "time_out_at"), ("sign_out", "signed_out_at")):
        rows = db.execute(f"""SELECT c.id, k.id AS chk FROM theatre_cases c LEFT JOIN theatre_checklists k ON k.case_id = c.id AND k.phase = ?
                              WHERE c.clinic_id = ? AND c.{column} IS NOT NULL AND substr(c.{column}, 1, 10) BETWEEN ? AND ?""",
                          (phase, cid, start, end)).fetchall()
        out[phase] = {"done": len(rows), "answered": sum(1 for r in rows if r["chk"])}
    return out
