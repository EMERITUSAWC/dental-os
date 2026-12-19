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
Audit entries say what happened and never carry the words typed.

Version 0.100 adds readings to a review (blood pressure, HbA1c in mmol/mol, peak flow in litres a minute, all optional), targets the
clinic sets per register (none are built in: a target is the highest reading the clinic counts as on target), and a reminder message to
everyone due a review who agreed to messages. The message never names the condition.

Version 0.102 links the registers to the rest of the record. A blood pressure taken on the Vitals page counts as the person's newest
reading when it is newer than the last one taken at a review (a review wins on the same day). An ICD-10 diagnosis recorded on a
treatment (0.52) that belongs to a register, but is not open on the problem list, is suggested for the problem list on the person's page,
and the register page lists such people as possible members. Nothing is added to the problem list without a clinician."""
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
READINGS = {"systolic": (50, 300), "diastolic": (20, 200), "hba1c": (15, 250), "peak_flow": (30, 1000)}
TARGETS = {"bp_sys_target": (80, 220), "bp_dia_target": (40, 140), "hba1c_target": (20, 200)}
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
    return {k: v["months"] for k, v in settings(db, cid).items()}


def settings(db, cid):
    """Per register: the review interval in months and the clinic's targets (None where the clinic set none)."""
    out = {k: {"months": DEFAULT_MONTHS, "bp_sys_target": None, "bp_dia_target": None, "hba1c_target": None} for k in REGISTERS}
    for r in db.execute("SELECT * FROM register_settings WHERE clinic_id = ?", (cid,)):
        out[r["register"]] = {"months": r["months"], "bp_sys_target": r["bp_sys_target"], "bp_dia_target": r["bp_dia_target"],
                              "hba1c_target": r["hba1c_target"]}
    return out


def _whole(text, lo, hi, message):
    text = str(text).strip() if text is not None else ""
    if not text:
        return None
    if not (text.isascii() and text.isdigit()) or not lo <= int(text) <= hi:
        raise ProblemError(message)
    return int(text)


def set_targets(db, clinic, user, register, bp_sys="", bp_dia="", hba1c=""):
    """Set or clear the clinic's targets for a register. Blood pressure needs both numbers or neither; HbA1c is for diabetes only."""
    if user["role"] != "manager":
        raise ProblemError("Only a manager can set a register's targets.")
    if register not in REGISTERS:
        raise ProblemError("Pick a register from the list.")
    sys_t = _whole(bp_sys, *TARGETS["bp_sys_target"], "Give the blood pressure target as two whole numbers, such as 140 over 90.")
    dia_t = _whole(bp_dia, *TARGETS["bp_dia_target"], "Give the blood pressure target as two whole numbers, such as 140 over 90.")
    if (sys_t is None) != (dia_t is None) or (sys_t is not None and sys_t <= dia_t):
        raise ProblemError("Give the blood pressure target as two whole numbers, such as 140 over 90.")
    a1c = _whole(hba1c, *TARGETS["hba1c_target"], "Give the HbA1c target in mmol/mol, from 20 to 200.")
    if a1c is not None and register != "diabetes":
        raise ProblemError("An HbA1c target is only for the diabetes register.")
    cid = clinic["id"]
    if not db.execute("SELECT 1 FROM register_settings WHERE clinic_id = ? AND register = ?", (cid, register)).fetchone():
        db.execute("INSERT INTO register_settings(clinic_id, register, months) VALUES (?,?,?)", (cid, register, DEFAULT_MONTHS))
    db.execute("UPDATE register_settings SET bp_sys_target = ?, bp_dia_target = ?, hba1c_target = ? WHERE clinic_id = ? AND register = ?",
               (sys_t, dia_t, a1c, cid, register))
    audit.log(db, cid, user["id"], "register.targets", "clinic", cid, register)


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
    conf = settings(db, cid)[register]
    months = conf["months"]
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
        read = latest_readings(db, cid, r["patient_id"])
        bp_above = bool(conf["bp_sys_target"] and read["bp"] and (read["bp"][0] > conf["bp_sys_target"] or read["bp"][1] > conf["bp_dia_target"]))
        a1c_above = bool(conf["hba1c_target"] and read["hba1c"] and read["hba1c"] > conf["hba1c_target"])
        out.append(dict(r, codes=", ".join(r["codes"]), last_review=last, due_on=due.isoformat(), due=due <= now.date(), readings=read,
                        bp_above=bp_above, hba1c_above=a1c_above, above=bp_above or a1c_above))
    return sorted(out, key=lambda x: (x["due_on"], x["last_name"], x["first_name"], x["patient_id"]))


# 0.110: a lab test can count as an HbA1c reading on the registers. A result in percent (DCCT) is turned into mmol/mol (IFCC) with the IFCC
# master equation, mmol/mol = (percent - 2.15) x 10.929, and rounded to a whole number.
LAB_READINGS = {"hba1c_mmol": "HbA1c in mmol/mol", "hba1c_percent": "HbA1c in percent (turned into mmol/mol)"}
HBA1C_RANGE = (15, 250)


def set_lab_reading(db, clinic, user, test_id, kind):
    """A manager says whether a lab test counts as a register reading, and in which unit. An empty kind stops it counting."""
    cid = clinic["id"]
    if user["role"] != "manager":
        raise ProblemError("Only a manager can change what counts on the registers.")
    row = db.execute("SELECT id FROM lab_tests WHERE id = ? AND clinic_id = ?", (test_id, cid)).fetchone() if _is_id(test_id) else None
    if not row:
        raise ProblemError("That lab test was not found.")
    kind = kind or ""
    if kind and kind not in LAB_READINGS:
        raise ProblemError("Pick what the test counts as, from the list.")
    db.execute("UPDATE lab_tests SET register_reading = ? WHERE id = ? AND clinic_id = ?", (kind, test_id, cid))
    audit.log(db, cid, user["id"], "register.lab_reading", "lab_test", test_id, kind or "none")


def lab_hba1c(kind, value):
    """An HbA1c result as whole mmol/mol, or None when it is not a plain number in the range a person can have."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if kind == "hba1c_percent":
        number = (number - 2.15) * 10.929
    elif kind != "hba1c_mmol":
        return None
    whole = int(round(number))
    return whole if HBA1C_RANGE[0] <= whole <= HBA1C_RANGE[1] else None


def latest_readings(db, cid, pid):
    """The newest blood pressure, HbA1c and peak flow from any of the person's reviews, each with its date. Blood pressure can also come from
    the Vitals page (0.102), and HbA1c from a checked lab result of a test that counts on the registers (0.110); the newer wins, a review on
    the same day."""
    out = {"bp": None, "bp_on": None, "bp_from": None, "hba1c": None, "hba1c_on": None, "hba1c_from": None, "peak_flow": None, "peak_flow_on": None}
    r = db.execute("""SELECT systolic, diastolic, reviewed_on FROM register_reviews WHERE clinic_id = ? AND patient_id = ? AND systolic IS NOT NULL
                      ORDER BY reviewed_on DESC, id DESC LIMIT 1""", (cid, pid)).fetchone()
    if r:
        out["bp"], out["bp_on"], out["bp_from"] = (r["systolic"], r["diastolic"]), r["reviewed_on"], "review"
    v = db.execute("""SELECT bp_systolic, bp_diastolic, taken_at FROM vitals WHERE clinic_id = ? AND patient_id = ?
                      AND bp_systolic IS NOT NULL AND bp_diastolic IS NOT NULL ORDER BY taken_at DESC, id DESC LIMIT 1""", (cid, pid)).fetchone()
    if v and (out["bp_on"] is None or v["taken_at"][:10] > out["bp_on"]):
        out["bp"], out["bp_on"], out["bp_from"] = (v["bp_systolic"], v["bp_diastolic"]), v["taken_at"][:10], "vitals"
    for col in ("hba1c", "peak_flow"):
        r = db.execute(f"""SELECT {col}, reviewed_on FROM register_reviews WHERE clinic_id = ? AND patient_id = ? AND {col} IS NOT NULL
                           ORDER BY reviewed_on DESC, id DESC LIMIT 1""", (cid, pid)).fetchone()
        if r:
            out[col], out[col + "_on"] = r[col], r["reviewed_on"]
    if out["hba1c"] is not None:
        out["hba1c_from"] = "review"
    for lab in db.execute("""SELECT o.result_value, o.verified_at, t.register_reading FROM lab_orders o JOIN lab_tests t ON t.id = o.test_id AND t.clinic_id = o.clinic_id
                             WHERE o.clinic_id = ? AND o.patient_id = ? AND o.status = 'verified' AND t.register_reading IN ('hba1c_mmol','hba1c_percent')
                             ORDER BY o.verified_at DESC, o.id DESC""", (cid, pid)):
        value = lab_hba1c(lab["register_reading"], lab["result_value"])
        if value is None:
            continue
        if out["hba1c_on"] is None or lab["verified_at"][:10] > out["hba1c_on"]:
            out["hba1c"], out["hba1c_on"], out["hba1c_from"] = value, lab["verified_at"][:10], "lab"
        break
    return out


def summary(db, clinic, now=None):
    """Per register: how many people are on it, how many are due a review today, how many are above a target the clinic set, and how
    many have one of its diagnoses on a treatment but not on their problem list."""
    out = []
    for key, label in REGISTERS.items():
        m = members(db, clinic, key, now)
        out.append({"register": key, "label": label, "people": len(m), "due": sum(1 for x in m if x["due"]),
                    "above": sum(1 for x in m if x["above"]), "possible": len(possible_members(db, clinic, key))})
    return out


def _readings(values):
    values = values or {}
    out = {}
    for key, (lo, hi) in READINGS.items():
        message = {"systolic": "Give the blood pressure as two whole numbers, such as 130 over 85.",
                   "diastolic": "Give the blood pressure as two whole numbers, such as 130 over 85.",
                   "hba1c": "Give HbA1c in mmol/mol as a whole number, from 15 to 250.",
                   "peak_flow": "Give peak flow in litres a minute as a whole number, from 30 to 1000."}[key]
        out[key] = _whole(values.get(key), lo, hi, message)
    if (out["systolic"] is None) != (out["diastolic"] is None) or (out["systolic"] is not None and out["systolic"] <= out["diastolic"]):
        raise ProblemError("Give the blood pressure as two whole numbers, such as 130 over 85.")
    return out


def review(db, clinic, user, pid, register, on="", now=None, readings=None):
    """Record that a person on a register was reviewed, with any readings taken. Returns the review's id."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinician(user)
    if register not in REGISTERS:
        raise ProblemError("Pick a register from the list.")
    if not any(m["patient_id"] == pid for m in members(db, clinic, register, now)):
        raise ProblemError("That person is not on this register.")
    day = _day(on, now.date(), "date of the review") or now.date().isoformat()
    vals = _readings(readings)
    if db.execute("SELECT 1 FROM register_reviews WHERE clinic_id = ? AND patient_id = ? AND register = ? AND reviewed_on = ?",
                  (cid, pid, register, day)).fetchone():
        raise ProblemError("A review is already recorded for that day.")
    rid = db.execute("""INSERT INTO register_reviews(clinic_id, patient_id, register, reviewed_on, reviewed_by, systolic, diastolic, hba1c, peak_flow)
                        VALUES (?,?,?,?,?,?,?,?,?)""", (cid, pid, register, day, user["id"], vals["systolic"], vals["diastolic"], vals["hba1c"],
                                                       vals["peak_flow"])).lastrowid
    audit.log(db, cid, user["id"], "register.review", "patient", pid, register)
    return rid


def reviews_for_patient(db, cid, pid):
    return db.execute("""SELECT r.*, u.display_name AS by_name FROM register_reviews r LEFT JOIN users u ON u.id = r.reviewed_by
                         WHERE r.clinic_id = ? AND r.patient_id = ? ORDER BY r.reviewed_on DESC, r.id DESC""", (cid, pid)).fetchall()


# ------------------------------------------------------------------------------------------------------------------------------ reminders
def _key(register, pid, due_on):
    return f"regrev:{register}:{pid}:{due_on}"


def queue_reminders(db, clinic, user, register, now=None):
    """Put a "your regular health review is due" message on the send list for everyone due on the register who agreed to messages.
    One message per person per due date. Returns how many were queued, left out for no consent, and already on the list."""
    from . import outbox
    cid, now = clinic["id"], _now(clinic, now)
    _clinician(user)
    out = {"queued": 0, "no_consent": 0, "already": 0}
    for m in members(db, clinic, register, now):
        if not m["due"]:
            continue
        ok = db.execute("SELECT reminders_ok FROM patients WHERE id = ? AND clinic_id = ?", (m["patient_id"], cid)).fetchone()
        if not (ok and ok["reminders_ok"]):
            out["no_consent"] += 1
        elif outbox._enqueue(db, cid, m["patient_id"], "register_review", "care", now.date().isoformat(), _key(register, m["patient_id"], m["due_on"])):
            out["queued"] += 1
        else:
            out["already"] += 1
    audit.log(db, cid, user["id"], "register.remind", "clinic", cid, f"{register}, {out['queued']} queued")
    return out


def still_due(db, clinic, pid, key, now=None):
    """For the send list: is the person still due the review this queued message was about?"""
    parts = (key or "").split(":")
    if len(parts) != 4 or parts[1] not in REGISTERS:
        return False
    return any(m["patient_id"] == pid and m["due"] and m["due_on"] == parts[3] for m in members(db, clinic, parts[1], now))


# ------------------------------------------------------------------------------------------------------------------------------ suggestions
def _coded(db, cid, pid=None):
    """Diagnoses recorded on treatments that are not cancelled or voided, one row per person and code, with the first day seen."""
    sql = """SELECT pr.patient_id, pr.dx_code AS code, MIN(substr(COALESCE(pr.done_on, pr.planned_on), 1, 10)) AS first_seen
             FROM procedures pr JOIN patients p ON p.id = pr.patient_id
             WHERE pr.clinic_id = ? AND pr.dx_code IS NOT NULL AND pr.dx_code != '' AND pr.status IN ('planned', 'done')
               AND p.status != 'archived'"""
    args = [cid]
    if pid is not None:
        sql += " AND pr.patient_id = ?"
        args.append(pid)
    return db.execute(sql + " GROUP BY pr.patient_id, pr.dx_code ORDER BY pr.patient_id, pr.dx_code", args).fetchall()


def _open_codes(db, cid, pid):
    return {r["code"] for r in db.execute("SELECT code FROM patient_problems WHERE clinic_id = ? AND patient_id = ? AND status = 'active'", (cid, pid))}


def suggestions(db, cid, pid):
    """Register diagnoses on this person's treatments that are not open on their problem list."""
    names = diagnoses(db, cid)
    have = _open_codes(db, cid, pid)
    return [{"code": r["code"], "title": names.get(r["code"], ""), "register": register_of(r["code"]), "first_seen": r["first_seen"]}
            for r in _coded(db, cid, pid) if register_of(r["code"]) and r["code"] not in have]


def possible_members(db, clinic, register):
    """People with a diagnosis from this register on a treatment who are not on the register."""
    cid = clinic["id"]
    on = {m["patient_id"] for m in members(db, clinic, register)}          # members() refuses an unknown register
    found = {}
    for r in _coded(db, cid):
        if register_of(r["code"]) != register or r["patient_id"] in on:
            continue
        m = found.setdefault(r["patient_id"], {"patient_id": r["patient_id"], "codes": [], "first_seen": r["first_seen"]})
        m["codes"].append(r["code"])
        m["first_seen"] = min(m["first_seen"], r["first_seen"])
    out = []
    for pid, m in found.items():
        p = db.execute("SELECT first_name, last_name FROM patients WHERE id = ?", (pid,)).fetchone()
        out.append(dict(m, codes=", ".join(m["codes"]), first_name=p["first_name"], last_name=p["last_name"]))
    return sorted(out, key=lambda x: (x["last_name"], x["first_name"], x["patient_id"]))
