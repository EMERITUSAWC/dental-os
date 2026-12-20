"""HIV care and treatment register (version 0.160): people living with HIV, the start of antiretroviral therapy (ART), viral load results,
adherence counselling and how each person's care ends.

Every person diagnosed is offered ART, whatever their CD4 count (WHO has advised treating everyone since 2015), so a case with no ART start
shows that start as due. What is due after the start follows WHO's information note on treatment monitoring (WHO/HIV/2017.22, July 2017):
- routine viral load tests at 6 and 12 months after the start of ART and every 12 months after that (here: the first from 182 days after
  the start, the second from 365 days when the first came more than 60 days before that, then 365 days after the last test);
- a viral load above 1,000 copies a millilitre is not suppressed: adherence is looked at (counselling is shown as due until it is recorded
  after that result) and the test is repeated after 3 to 6 months (here: due from 91 days, overdue after 182);
- treatment failure is a viral load above 1,000 on two tests in a row at least three months apart, with counselling between them; the
  register then shows a review for a change of treatment as due. Changing treatment is the clinician's decision, never the register's.
These are WHO's 2017 rules; a clinic follows its national guideline, and Ghana's may set other intervals.

HIV status, results and notes are kept on the case only. Audit entries say what happened, never a result, a regimen or a note. Front desk
staff cannot open any of it."""

from datetime import timedelta

from . import audit, patients as P, permissions
from .maternity import STRIKE_REASONS, MaternityError as HivError, _date, _is_id, _note, _today
from .tb import add_months
from .timeutil import parse_date

OUTCOMES = {"transferred_out": "Transferred to another clinic", "lost": "Lost to follow-up", "died": "Died", "stopped": "Stopped treatment"}
DUES = {"start_art": "Start ART (WHO advises treatment for everyone)", "viral_load": "Routine viral load test",
        "counselling": "Adherence counselling after a high viral load", "repeat_vl": "Repeat viral load after a high result",
        "review_switch": "Treatment failure by WHO's definition: review for a change of treatment"}
STATES = {"suppressed": "Suppressed (1,000 copies/ml or fewer)", "not_suppressed": "Not suppressed (over 1,000 copies/ml)"}
HIGH, FIRST_DAYS, SECOND_DAYS, EVERY_DAYS, REPEAT_FROM, REPEAT_BY, FAIL_GAP = 1000, 182, 365, 365, 91, 182, 90
MAX_COPIES, MAX_REGIMEN, MAX_BACK_DAYS, EARLY_DAYS = 10_000_000, 60, 50 * 366, 60


def suppressed(copies):
    return copies <= HIGH


def _person(db, cid, pid):
    person = P.get(db, cid, pid) if _is_id(pid) else None
    if not person:
        raise HivError("That person was not found.")
    if person["anonymised_on"]:
        raise HivError("That person has been anonymised.")
    return person


def _day(text, today):
    day = today if text in (None, "") else _date(text)
    if day > today:
        raise HivError("The date cannot be in the future.")
    if (today - day).days > MAX_BACK_DAYS:
        raise HivError("The date is too long ago.")
    return day


def _clinical(user):
    if not permissions.can_clinical(user):
        raise HivError("Only clinical staff can use the HIV register.")


def _regimen(text):
    text = text.strip() if isinstance(text, str) else ""
    if len(text) > MAX_REGIMEN:
        raise HivError("Keep the regimen to 60 characters or fewer.")
    return text


def open_case(db, clinic, user, pid, diagnosed_on, art_started_on=None, regimen="", now=None):
    cid, today = clinic["id"], _today(clinic, now)
    _clinical(user)
    _person(db, cid, pid)
    diagnosed = _day(diagnosed_on, today)
    started = None if art_started_on in (None, "") else _day(art_started_on, today)
    if started and started < diagnosed:
        raise HivError("ART cannot start before the diagnosis.")
    regimen = _regimen(regimen)
    if db.execute("SELECT 1 FROM hiv_cases WHERE clinic_id = ? AND patient_id = ? AND outcome = '' AND void_reason = ''", (cid, pid)).fetchone():
        raise HivError("This person is already on the register.")
    case_id = db.execute("INSERT INTO hiv_cases(clinic_id, patient_id, diagnosed_on, art_started_on, regimen, recorded_by) VALUES (?,?,?,?,?,?)",
                         (cid, pid, diagnosed.isoformat(), started.isoformat() if started else None, regimen, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "hiv.open", "hiv_case", case_id, "")
    return case_id


def _case(db, cid, case_id, open_only=True):
    row = db.execute("SELECT * FROM hiv_cases WHERE id = ? AND clinic_id = ?", (case_id, cid)).fetchone() if _is_id(case_id) else None
    if not row or row["void_reason"]:
        raise HivError("That case was not found.")
    if open_only and row["outcome"]:
        raise HivError("This case is closed.")
    return row


def start_art(db, clinic, user, case_id, started_on=None, regimen="", now=None):
    cid, today = clinic["id"], _today(clinic, now)
    _clinical(user)
    case = _case(db, cid, case_id)
    if case["art_started_on"]:
        raise HivError("ART has already started.")
    day = _day(started_on, today)
    if day < parse_date(case["diagnosed_on"]):
        raise HivError("ART cannot start before the diagnosis.")
    db.execute("UPDATE hiv_cases SET art_started_on = ?, regimen = ? WHERE id = ? AND clinic_id = ?", (day.isoformat(), _regimen(regimen), case_id, cid))
    audit.log(db, cid, user["id"], "hiv.art_start", "hiv_case", case_id, "")


def set_regimen(db, clinic, user, case_id, regimen, now=None):
    cid = clinic["id"]
    _clinical(user)
    case = _case(db, cid, case_id)
    if not case["art_started_on"]:
        raise HivError("Record the start of ART first.")
    regimen = _regimen(regimen)
    if not regimen:
        raise HivError("Give the regimen.")
    db.execute("UPDATE hiv_cases SET regimen = ? WHERE id = ? AND clinic_id = ?", (regimen, case_id, cid))
    audit.log(db, cid, user["id"], "hiv.regimen", "hiv_case", case_id, "")


def add_viral_load(db, clinic, user, case_id, copies, sampled_on=None, now=None):
    """`copies` is a whole number of copies a millilitre; 0 means not detected."""
    cid, today = clinic["id"], _today(clinic, now)
    _clinical(user)
    case = _case(db, cid, case_id)
    if not case["art_started_on"]:
        raise HivError("Record the start of ART first.")
    if not _is_id(copies) or not 0 <= copies <= MAX_COPIES:
        raise HivError("Give the viral load as a whole number of copies a millilitre, 0 if not detected.")
    day = _day(sampled_on, today)
    if day < parse_date(case["art_started_on"]):
        raise HivError("A viral load on treatment cannot be before the start of ART.")
    if db.execute("SELECT 1 FROM hiv_viral_loads WHERE clinic_id = ? AND case_id = ? AND sampled_on = ? AND void_reason = ''",
                  (cid, case_id, day.isoformat())).fetchone():
        raise HivError("There is already a viral load on that day.")
    vid = db.execute("INSERT INTO hiv_viral_loads(clinic_id, case_id, sampled_on, copies, recorded_by) VALUES (?,?,?,?,?)",
                     (cid, case_id, day.isoformat(), copies, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "hiv.viral_load", "hiv_case", case_id, "")
    return vid


def add_counselling(db, clinic, user, case_id, held_on=None, note="", now=None):
    cid, today = clinic["id"], _today(clinic, now)
    _clinical(user)
    _case(db, cid, case_id)
    day = _day(held_on, today)
    note = _note(note, 300)
    if db.execute("SELECT 1 FROM hiv_counselling WHERE clinic_id = ? AND case_id = ? AND held_on = ? AND void_reason = ''",
                  (cid, case_id, day.isoformat())).fetchone():
        raise HivError("There is already a counselling session on that day.")
    sid = db.execute("INSERT INTO hiv_counselling(clinic_id, case_id, held_on, note, recorded_by) VALUES (?,?,?,?,?)",
                     (cid, case_id, day.isoformat(), note, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "hiv.counselling", "hiv_case", case_id, "")
    return sid


def close(db, clinic, user, case_id, outcome, closed_on=None, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    _clinical(user)
    case = _case(db, cid, case_id)
    if not isinstance(outcome, str) or outcome not in OUTCOMES:
        raise HivError("Pick the outcome, from the list.")
    day = _day(closed_on, today)
    if day < parse_date(case["diagnosed_on"]):
        raise HivError("A case cannot close before the diagnosis.")
    db.execute("UPDATE hiv_cases SET outcome = ?, closed_on = ? WHERE id = ? AND clinic_id = ?", (outcome, day.isoformat(), case_id, cid))
    audit.log(db, cid, user["id"], "hiv.close", "hiv_case", case_id, outcome)


def _strike(db, clinic, user, table, row_id, reason, who_may, now):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_sign(user):
        raise HivError(who_may)
    row = db.execute(f"SELECT * FROM {table} WHERE id = ? AND clinic_id = ?", (row_id, cid)).fetchone() if _is_id(row_id) else None
    if not row or row["void_reason"]:
        raise HivError("That entry was not found.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise HivError("Pick why it is struck out, from the list.")
    db.execute(f"UPDATE {table} SET void_reason = ?, voided_at = ? WHERE id = ? AND clinic_id = ?", (reason, today.isoformat(), row_id, cid))
    return row


def strike_viral_load(db, clinic, user, vid, reason, now=None):
    row = _strike(db, clinic, user, "hiv_viral_loads", vid, reason, "Only a dentist or a manager can strike out a result.", now)
    audit.log(db, clinic["id"], user["id"], "hiv.viral_load_strike", "hiv_case", row["case_id"], reason)


def strike_counselling(db, clinic, user, sid, reason, now=None):
    row = _strike(db, clinic, user, "hiv_counselling", sid, reason, "Only a dentist or a manager can strike out a session.", now)
    audit.log(db, clinic["id"], user["id"], "hiv.counselling_strike", "hiv_case", row["case_id"], reason)


def strike_case(db, clinic, user, case_id, reason, now=None):
    _strike(db, clinic, user, "hiv_cases", case_id, reason, "Only a dentist or a manager can strike out a case.", now)
    audit.log(db, clinic["id"], user["id"], "hiv.strike", "hiv_case", case_id, reason)


def due(case, loads, sessions, today):
    """What is due for one case, with the day the next viral load falls due: (list of keys of DUES, date or None)."""
    if case["outcome"] or case["void_reason"]:
        return [], None
    if not case["art_started_on"]:
        return ["start_art"], None
    started = parse_date(case["art_started_on"])
    loads = [v for v in loads if not v["void_reason"]]
    sessions = [s for s in sessions if not s["void_reason"]]
    if loads and not suppressed(loads[-1]["copies"]):
        last = loads[-1]
        last_day = parse_date(last["sampled_on"])
        out = []
        before = loads[-2] if len(loads) > 1 else None
        if before and not suppressed(before["copies"]) and (last_day - parse_date(before["sampled_on"])).days >= FAIL_GAP \
                and any(before["sampled_on"] <= s["held_on"] <= last["sampled_on"] for s in sessions):
            out.append("review_switch")
        if not any(s["held_on"] >= last["sampled_on"] for s in sessions):
            out.append("counselling")
        when = last_day + timedelta(days=REPEAT_FROM)
        if today >= when:
            out.append("repeat_vl")
        return out, when
    if not loads:
        when = started + timedelta(days=FIRST_DAYS)
    elif len(loads) == 1 and parse_date(loads[0]["sampled_on"]) < started + timedelta(days=SECOND_DAYS - EARLY_DAYS):
        when = started + timedelta(days=SECOND_DAYS)
    else:
        when = parse_date(loads[-1]["sampled_on"]) + timedelta(days=EVERY_DAYS)
    return (["viral_load"] if today >= when else []), when


def _show(db, cid, case, today):
    c = dict(case)
    c["loads"] = [dict(v) for v in db.execute("SELECT * FROM hiv_viral_loads WHERE clinic_id = ? AND case_id = ? ORDER BY sampled_on, id", (cid, case["id"]))]
    c["sessions"] = [dict(s) for s in db.execute("SELECT * FROM hiv_counselling WHERE clinic_id = ? AND case_id = ? ORDER BY held_on, id", (cid, case["id"]))]
    for v in c["loads"]:
        v["state"] = "suppressed" if suppressed(v["copies"]) else "not_suppressed"
    c["due"], c["next_vl"] = due(case, c["loads"], c["sessions"], today)
    standing = [v for v in c["loads"] if not v["void_reason"]]
    c["last"] = standing[-1] if standing else None
    c["overdue"] = "repeat_vl" in c["due"] and (today - parse_date(c["last"]["sampled_on"])).days > REPEAT_BY
    return c


def for_patient(db, clinic, pid, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    rows = db.execute("SELECT * FROM hiv_cases WHERE clinic_id = ? AND patient_id = ? ORDER BY (void_reason = '') DESC, diagnosed_on DESC, id DESC", (cid, pid))
    cases = [_show(db, cid, c, today) for c in rows]
    return {"cases": cases, "open": next((c for c in cases if not c["outcome"] and not c["void_reason"]), None)}


def board(db, clinic, now=None):
    """Open cases, most due first, with the three measures: on ART, a viral load in the last year, and suppressed at the last test in that year."""
    cid, today = clinic["id"], _today(clinic, now)
    rows = db.execute("""SELECT c.*, p.first_name, p.last_name FROM hiv_cases c JOIN patients p ON p.id = c.patient_id AND p.clinic_id = c.clinic_id
                         WHERE c.clinic_id = ? AND c.outcome = '' AND c.void_reason = ''""", (cid,)).fetchall()
    out = [dict(_show(db, cid, c, today), name=f"{c['first_name']} {c['last_name']}") for c in rows]
    out.sort(key=lambda c: (-len(c["due"]), c["name"], c["id"]))
    year_ago = (today - timedelta(days=365)).isoformat()
    tested = [c for c in out if c["last"] and c["last"]["sampled_on"] > year_ago]
    measures = {"open": len(out), "on_art": sum(1 for c in out if c["art_started_on"]), "tested": len(tested),
                "suppressed": sum(1 for c in tested if c["last"]["state"] == "suppressed")}
    return {"rows": out, "measures": measures}


def report(db, clinic, start, end):
    """Cases diagnosed, ART started, viral loads (and how many were suppressed) and cases closed by outcome between two dates, at most two years apart."""
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise HivError("Give both dates as 2026-12-31.")
    if last < first:
        raise HivError("The end date must not be before the start date.")
    if (last - first).days > 731:
        raise HivError("Pick at most two years.")
    cid, span = clinic["id"], (first.isoformat(), last.isoformat())
    live = "clinic_id = ? AND void_reason = ''"
    one = lambda sql: db.execute(sql, (cid,) + span).fetchone()[0]
    loads = db.execute(f"""SELECT v.copies FROM hiv_viral_loads v JOIN hiv_cases c ON c.id = v.case_id AND c.clinic_id = v.clinic_id
                           WHERE v.clinic_id = ? AND v.void_reason = '' AND c.void_reason = '' AND v.sampled_on BETWEEN ? AND ?""", (cid,) + span).fetchall()
    closed = db.execute(f"SELECT outcome FROM hiv_cases WHERE {live} AND closed_on BETWEEN ? AND ?", (cid,) + span).fetchall()
    return {"diagnosed": one(f"SELECT COUNT(*) FROM hiv_cases WHERE {live} AND diagnosed_on BETWEEN ? AND ?"),
            "started": one(f"SELECT COUNT(*) FROM hiv_cases WHERE {live} AND art_started_on BETWEEN ? AND ?"),
            "loads": len(loads), "suppressed": sum(1 for v in loads if suppressed(v["copies"])),
            "closed": len(closed), "outcomes": {k: sum(1 for r in closed if r["outcome"] == k) for k in OUTCOMES}}
