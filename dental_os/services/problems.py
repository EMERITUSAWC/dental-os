"""Problem list and disease registers (version 0.99): the first step of population health.

A clinician records a person's long-term problems as ICD-10 codes, each with an optional date it began, and marks one resolved when it
is over. One problem with the same code is open at a time. The code and its title come from the clinic's diagnosis list (the dental
starter list of 0.52 and the codes the clinic adds), or the clinician types a title for any well-formed ICD-10 code.

A disease register is everyone with an open problem in a set of ICD-10 codes. Four registers are built in, by the WHO's ICD-10 blocks
(5th edition, as shown in NHS Digital's classification browser):

  diabetes      E10 to E14, the block "Diabetes mellitus"
  hypertension  I10 to I15, the block "Hypertensive diseases" (I14 is not used)
  asthma        J45 and J46, asthma and status asthmaticus
  copd          J41 to J44, chronic bronchitis, emphysema and other chronic obstructive pulmonary disease

Each person on a register should be reviewed at an interval the clinic sets per register (12 months unless it is changed). A clinician
records a review; the register shows who is due, oldest first. The intervals are the clinic's choice: no clinical guideline is built in.
Audit entries say what happened and never carry the words typed."""
import re
from datetime import date, timedelta

from . import audit, patients as P
from .ghclaims import CODE, diagnoses
from .timeutil import now_local, parse_date, to_str

REGISTERS = {"diabetes": "Diabetes", "hypertension": "High blood pressure", "asthma": "Asthma", "copd": "COPD (chronic obstructive lung disease)"}
REGISTER_CODES = {"diabetes": ("E10", "E11", "E12", "E13", "E14"), "hypertension": ("I10", "I11", "I12", "I13", "I15"),
                  "asthma": ("J45", "J46"), "copd": ("J41", "J42", "J43", "J44")}
STATUS_WORDS = {"active": "Open", "resolved": "Resolved"}
DEFAULT_MONTHS = 12
MAX_TITLE = 200


class ProblemError(Exception):
    pass


def _is_id(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _now(clinic, now):
    return now or now_local(clinic["timezone"])


def _clinician(user):
    if user["role"] not in ("dentist", "manager", "assistant"):
        raise ProblemError("Only clinical staff can change the problem list.")


def register_of(code):
    """The register a code belongs to, or None."""
    head = (code or "")[:3]
    for key, codes in REGISTER_CODES.items():
        if head in codes:
            return key
    return None


def _day(text, today, what):
    text = (text or "").strip()
    if not text:
        return None
    try:
        d = parse_date(text)
    except ValueError:
        d = None
    if d is None or d.isoformat() != text:
        raise ProblemError("Give dates as 2026-12-31.")
    if d > today:
        raise ProblemError("A date cannot be in the future.")
    return text


# ------------------------------------------------------------------------------------------------------------------------------ problems
def for_patient(db, cid, pid):
    rows = db.execute("""SELECT pr.*, u.display_name AS by_name FROM patient_problems pr LEFT JOIN users u ON u.id = pr.recorded_by
                         WHERE pr.clinic_id = ? AND pr.patient_id = ? ORDER BY pr.status, pr.code, pr.id DESC""", (cid, pid)).fetchall()
    return [dict(r, register=register_of(r["code"])) for r in rows]


def add(db, clinic, user, pid, code, title="", onset="", now=None):
    """Record a problem. The title comes from the clinic's diagnosis list when the code is on it. Returns the problem's id."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinician(user)
    p = P.get(db, cid, pid) if _is_id(pid) else None
    if not p:
        raise ProblemError("That patient was not found.")
    if p["status"] == "archived":
        raise ProblemError("This record is archived, so no problem can be added to it.")
    code = code.strip().upper() if isinstance(code, str) else ""
    if not CODE.match(code):
        raise ProblemError("An ICD-10 code looks like E11.9: a letter, two digits, and maybe a point and one or two more.")
    title = " ".join(title.split()) if isinstance(title, str) else ""
    title = title or diagnoses(db, cid).get(code, "")
    if not title:
        raise ProblemError("That code is not on the clinic's list. Type its title.")
    if len(title) > MAX_TITLE:
        raise ProblemError("Keep the title under 200 characters.")
    onset = _day(onset, now.date(), "date it began")
    if db.execute("SELECT 1 FROM patient_problems WHERE clinic_id = ? AND patient_id = ? AND code = ? AND status = 'active'", (cid, pid, code)).fetchone():
        raise ProblemError("That problem is already open for this person.")
    prid = db.execute("""INSERT INTO patient_problems(clinic_id, patient_id, code, title, onset, recorded_by, recorded_at)
                         VALUES (?,?,?,?,?,?,?)""", (cid, pid, code, title, onset, user["id"], to_str(now))).lastrowid
    audit.log(db, cid, user["id"], "problem.add", "patient", pid, code)
    return prid


def resolve(db, clinic, user, problem_id, on="", now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _clinician(user)
    row = db.execute("SELECT * FROM patient_problems WHERE id = ? AND clinic_id = ?", (problem_id, cid)).fetchone() if _is_id(problem_id) else None
    if not row:
        raise ProblemError("That problem was not found.")
    if row["status"] != "active":
        raise ProblemError("That problem is already resolved.")
    day = _day(on, now.date(), "date it was resolved") or now.date().isoformat()
    if row["onset"] and day < row["onset"]:
        raise ProblemError("A problem cannot be resolved before it began.")
    db.execute("UPDATE patient_problems SET status = 'resolved', resolved_on = ? WHERE id = ?", (day, row["id"]))
    audit.log(db, cid, user["id"], "problem.resolve", "patient", row["patient_id"], row["code"])


# ------------------------------------------------------------------------------------------------------------------------------ registers
def intervals(db, cid):
    out = {k: DEFAULT_MONTHS for k in REGISTERS}
    for r in db.execute("SELECT register, months FROM register_settings WHERE clinic_id = ?", (cid,)):
        out[r["register"]] = r["months"]
    return out


def set_interval(db, clinic, user, register, months):
    if user["role"] != "manager":
        raise ProblemError("Only a manager can change how often a register is reviewed.")
    if register not in REGISTERS:
        raise ProblemError("Pick a register from the list.")
    text = str(months).strip() if months is not None else ""
    if not (text.isascii() and text.isdigit()) or not 1 <= int(text) <= 60:
        raise ProblemError("Give the review interval as a whole number of months from 1 to 60.")
    cid = clinic["id"]
    if db.execute("SELECT 1 FROM register_settings WHERE clinic_id = ? AND register = ?", (cid, register)).fetchone():
        db.execute("UPDATE register_settings SET months = ? WHERE clinic_id = ? AND register = ?", (int(text), cid, register))
    else:
        db.execute("INSERT INTO register_settings(clinic_id, register, months) VALUES (?,?,?)", (cid, register, int(text)))
    audit.log(db, cid, user["id"], "register.interval", "clinic", cid, f"{register}, {int(text)} months")


def _add_months(d, months):
    y, m = divmod(d.month - 1 + months, 12)
    y, m = d.year + y, m + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(y, m, day)
        except ValueError:
            continue


def members(db, clinic, register, now=None):
    """Everyone on a register, with their last review and the day the next is due, due first. A person never reviewed is due from the
    day the problem was recorded."""
    cid, now = clinic["id"], _now(clinic, now)
    if register not in REGISTERS:
        raise ProblemError("Pick a register from the list.")
    months = intervals(db, cid)[register]
    codes = REGISTER_CODES[register]
    found = {}
    for r in db.execute(f"""SELECT pr.patient_id, pr.recorded_at, pr.code, p.first_name, p.last_name, p.dob, p.phone
                           FROM patient_problems pr JOIN patients p ON p.id = pr.patient_id
                           WHERE pr.clinic_id = ? AND pr.status = 'active' AND p.status != 'archived'
                             AND substr(pr.code, 1, 3) IN ({','.join('?' * len(codes))})
                           ORDER BY pr.code""", (cid, *codes)):
        m = found.setdefault(r["patient_id"], {"patient_id": r["patient_id"], "since": r["recorded_at"], "first_name": r["first_name"],
                                               "last_name": r["last_name"], "dob": r["dob"], "phone": r["phone"], "codes": []})
        m["since"] = min(m["since"], r["recorded_at"])
        m["codes"].append(r["code"])
    rows = list(found.values())
    out = []
    for r in rows:
        last = db.execute("SELECT MAX(reviewed_on) FROM register_reviews WHERE clinic_id = ? AND patient_id = ? AND register = ?",
                          (cid, r["patient_id"], register)).fetchone()[0]
        due = _add_months(parse_date(last), months) if last else parse_date(r["since"][:10])
        out.append(dict(r, codes=", ".join(r["codes"]), last_review=last, due_on=due.isoformat(), due=due <= now.date()))
    return sorted(out, key=lambda x: (x["due_on"], x["last_name"], x["first_name"], x["patient_id"]))


def summary(db, clinic, now=None):
    """Per register: how many people are on it and how many are due a review today."""
    out = []
    for key, label in REGISTERS.items():
        m = members(db, clinic, key, now)
        out.append({"register": key, "label": label, "people": len(m), "due": sum(1 for x in m if x["due"])})
    return out


def review(db, clinic, user, pid, register, on="", now=None):
    """Record that a person on a register was reviewed. Returns the review's id."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinician(user)
    if register not in REGISTERS:
        raise ProblemError("Pick a register from the list.")
    if not any(m["patient_id"] == pid for m in members(db, clinic, register, now)):
        raise ProblemError("That person is not on this register.")
    day = _day(on, now.date(), "date of the review") or now.date().isoformat()
    if db.execute("SELECT 1 FROM register_reviews WHERE clinic_id = ? AND patient_id = ? AND register = ? AND reviewed_on = ?",
                  (cid, pid, register, day)).fetchone():
        raise ProblemError("A review is already recorded for that day.")
    rid = db.execute("INSERT INTO register_reviews(clinic_id, patient_id, register, reviewed_on, reviewed_by) VALUES (?,?,?,?,?)",
                     (cid, pid, register, day, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "register.review", "patient", pid, register)
    return rid


def reviews_for_patient(db, cid, pid):
    return db.execute("""SELECT r.*, u.display_name AS by_name FROM register_reviews r LEFT JOIN users u ON u.id = r.reviewed_by
                         WHERE r.clinic_id = ? AND r.patient_id = ? ORDER BY r.reviewed_on DESC, r.id DESC""", (cid, pid)).fetchall()
