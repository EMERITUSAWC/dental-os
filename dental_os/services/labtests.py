"""In-house lab orders and results (version 0.84). A manager keeps the clinic's list of tests: a code, a name, the kind of specimen, the unit,
optional low and high reference limits, and a price. A clinician orders a test for a person. Taking the specimen puts the price on the person's
account as finished work ("Laboratory test"), when the price is above zero. Someone enters the result: for a test with limits it must be a number
and is flagged Low or High when it falls outside them, and the limits in force are copied onto the order so a later change never moves an old flag.
A different person must check the result before it is final. A manager can correct a result, and every correction keeps the value it replaced.
A manager can cancel a test after the specimen is taken, which voids the charge. The money goes through the ordinary account, so a closed
accounting period refuses a charge dated inside it. Audit entries say what happened and never carry words typed by anyone.
Outside lab results arrive separately through the HL7 inbox (0.78); this module is for tests the clinic runs itself.

0.95: a test can have reference ranges by sex and age (services/labpanels.py keeps them). When a result is entered, the most fitting range for
the person is used: one for their sex before one for anyone, and the narrowest age band that holds their age. A person with no date of birth
only gets ranges that cover every age. With no range that fits, the test's own limits are used. A test can also have critical limits, the
values that need someone told at once. A result beyond them is marked critical and raises an alert that stays open until a clinician records
who was told. The limits used are copied onto the order, so a later change never moves an old flag or alert."""
import re
from datetime import date
from decimal import Decimal

from . import audit, money, periodlock, treatment
from .billing import _begin
from .timeutil import now_local

CODE, CODE_NAME, CODE_CATEGORY = "LABTEST", "Laboratory test", "Laboratory"
SPECIMENS = {"blood": "Blood", "urine": "Urine", "stool": "Stool", "swab": "Swab", "saliva": "Saliva", "other": "Other"}
PRIORITIES = {"routine": "Routine", "urgent": "Urgent"}
STATUS_WORDS = {"ordered": "Waiting for the specimen", "collected": "Waiting for the result", "resulted": "Waiting to be checked",
                "verified": "Final", "cancelled": "Cancelled"}
FLAGS = {"L": "Low", "H": "High", "N": "Normal"}
OPEN = ("ordered", "collected", "resulted")
LIMITS_MESSAGE = "Limits must be numbers, and the low limit cannot be above the high one."
NUMBER_MESSAGE = "This test has limits, so the result must be a number."
_NUMBER = re.compile(r"-?\d{1,9}(\.\d{1,6})?")


class LabError(Exception):
    pass


def _today(clinic):
    return now_local(clinic["timezone"]).date()


def _is_id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _number(text):
    """The number typed as a Decimal, or None when it is not a plain number (no commas, no exponents, no NaN)."""
    text = text.strip() if isinstance(text, str) else ""
    return Decimal(text) if _NUMBER.fullmatch(text) else None


def beyond(crit_low, crit_high, value):
    """True when a number is at or beyond a critical limit. A value that is not a number is never critical."""
    number = _number(value)
    if number is None:
        return False
    return (crit_low is not None and number <= Decimal(crit_low)) or (crit_high is not None and number >= Decimal(crit_high))


def _age(dob, today):
    try:
        born = date.fromisoformat((dob or "")[:10])
    except ValueError:
        return None
    if born > today:
        return None
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def limits_for(db, cid, test, patient, today):
    """(low, high, range id) for this person: the most fitting range of the test, or the test's own limits (range id None)."""
    sex = {"male": "male", "female": "female"}.get((patient["gender"] or "").strip().lower())
    age = _age(patient["dob"], today)
    best = None
    for r in db.execute("SELECT * FROM lab_test_ranges WHERE clinic_id = ? AND test_id = ?", (cid, test["id"])):
        if r["sex"] != "any" and r["sex"] != sex:
            continue
        if age is None:
            if r["age_from"] != 0 or r["age_to"] is not None:
                continue
        elif age < r["age_from"] or (r["age_to"] is not None and age >= r["age_to"]):
            continue
        width = (r["age_to"] if r["age_to"] is not None else 1000) - r["age_from"]
        key = (0 if r["sex"] != "any" else 1, width, r["id"])
        if best is None or key < best[0]:
            best = (key, r)
    if best:
        return best[1]["ref_low"], best[1]["ref_high"], best[1]["id"]
    return test["ref_low"], test["ref_high"], None


def _alert(db, cid, order, value):
    db.execute("INSERT INTO lab_alerts(clinic_id, order_id, patient_id, value) VALUES (?,?,?,?)", (cid, order["id"], order["patient_id"], value))


def flag(low, high, value):
    """'L', 'H' or 'N' for a number against the limits; None when the test has no limits. A test with limits needs a number."""
    if low is None and high is None:
        return None
    number = _number(value)
    if number is None:
        raise LabError(NUMBER_MESSAGE)
    if low is not None and number < Decimal(low):
        return "L"
    if high is not None and number > Decimal(high):
        return "H"
    return "N"


# ------------------------------------------------------------------------------------------------------------------------------ the list of tests
def get_test(db, cid, test_id):
    if not _is_id(test_id):
        return None
    return db.execute("SELECT * FROM lab_tests WHERE id = ? AND clinic_id = ?", (test_id, cid)).fetchone()


def tests(db, cid, active_only=False):
    return db.execute("SELECT * FROM lab_tests WHERE clinic_id = ?" + (" AND active = 1" if active_only else "") + " ORDER BY name, id",
                      (cid,)).fetchall()


def _limit(text):
    text = (text or "").strip()
    if not text:
        return None
    if _number(text) is None:
        raise LabError(LIMITS_MESSAGE)
    return text


CRITICAL_MESSAGE = "Critical limits must be numbers, the low one at or below the low reference limit and the high one at or above the high one."


def save_test(db, clinic, user_id, test_id, code, name, specimen, unit, low, high, price_text, active=True, crit_low=None, crit_high=None):
    """Add a test (test_id None) or change one. Returns its id. 0.95: optional critical limits."""
    cid = clinic["id"]
    code = (code or "").strip().upper()
    if not code or len(code) > 20:
        raise LabError("Enter a short code for the test.")
    name = (name or "").strip()
    if not name or len(name) > 80:
        raise LabError("Enter the test name.")
    if specimen not in SPECIMENS:
        raise LabError("Pick a specimen type.")
    unit = (unit or "").strip()
    if len(unit) > 20:
        raise LabError("The unit is too long.")
    low, high = _limit(low), _limit(high)
    if low is not None and high is not None and Decimal(low) > Decimal(high):
        raise LabError(LIMITS_MESSAGE)
    try:
        crit_low, crit_high = _limit(crit_low), _limit(crit_high)
    except LabError:
        raise LabError(CRITICAL_MESSAGE)
    if (crit_low is not None and ((low is not None and Decimal(crit_low) > Decimal(low)) or (high is not None and Decimal(crit_low) >= Decimal(high)))) \
            or (crit_high is not None and ((high is not None and Decimal(crit_high) < Decimal(high)) or (low is not None and Decimal(crit_high) <= Decimal(low)))) \
            or (crit_low is not None and crit_high is not None and Decimal(crit_low) >= Decimal(crit_high)):
        raise LabError(CRITICAL_MESSAGE)
    try:
        price = money.parse_money(price_text, clinic["currency"], allow_zero=True)
    except ValueError as exc:
        raise LabError(str(exc))
    if test_id is not None and not get_test(db, cid, test_id):
        raise LabError("Pick a test from the clinic's list.")
    same = db.execute("SELECT id FROM lab_tests WHERE clinic_id = ? AND code = ?", (cid, code)).fetchone()
    if same and same["id"] != test_id:
        raise LabError("That code is already used.")
    if test_id is None:
        test_id = db.execute(
            """INSERT INTO lab_tests(clinic_id, code, name, specimen, unit, ref_low, ref_high, price_p, active, crit_low, crit_high)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (cid, code, name, specimen, unit, low, high, price, 1 if active else 0, crit_low, crit_high)).lastrowid
    else:
        db.execute("""UPDATE lab_tests SET code = ?, name = ?, specimen = ?, unit = ?, ref_low = ?, ref_high = ?, price_p = ?, active = ?,
                      crit_low = ?, crit_high = ? WHERE id = ? AND clinic_id = ?""",
                   (code, name, specimen, unit, low, high, price, 1 if active else 0, crit_low, crit_high, test_id, cid))
    audit.log(db, cid, user_id, "lab.test.save", "lab_test", test_id)
    return test_id


# ------------------------------------------------------------------------------------------------------------------------------ orders
def get_order(db, cid, order_id):
    if not _is_id(order_id):
        return None
    return db.execute("SELECT * FROM lab_orders WHERE id = ? AND clinic_id = ?", (order_id, cid)).fetchone()


def _must_find(db, cid, order_id):
    row = get_order(db, cid, order_id)
    if not row:
        raise LabError("That order was not found.")
    return row


def _code(db, cid):
    row = db.execute("SELECT id FROM procedure_codes WHERE clinic_id = ? AND code = ?", (cid, CODE)).fetchone()
    if row:
        return row[0]
    return db.execute("INSERT INTO procedure_codes(clinic_id, code, name, category, fee_p, active) VALUES (?,?,?,?,0,0)",
                      (cid, CODE, CODE_NAME, CODE_CATEGORY)).lastrowid


def place(db, clinic, user, patient_id, test_id, priority="routine"):
    """Order one test for one person. Returns the id of the order."""
    cid = clinic["id"]
    if priority not in PRIORITIES:
        raise LabError("Pick routine or urgent.")
    if not _is_id(patient_id) or not db.execute("SELECT 1 FROM patients WHERE id = ? AND clinic_id = ?", (patient_id, cid)).fetchone():
        raise LabError("That person was not found.")
    _begin(db)
    test = get_test(db, cid, test_id)
    if not test or not test["active"]:
        raise LabError("Pick a test from the clinic's list.")
    if db.execute("SELECT 1 FROM lab_orders WHERE clinic_id = ? AND patient_id = ? AND test_id = ? AND status IN ('ordered','collected')",
                  (cid, patient_id, test["id"])).fetchone():
        raise LabError("That test is already waiting for this person.")
    oid = db.execute("INSERT INTO lab_orders(clinic_id, patient_id, test_id, test_name, priority, ordered_by) VALUES (?,?,?,?,?,?)",
                     (cid, patient_id, test["id"], test["name"], priority, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "lab.order", "patient", patient_id)
    return oid


def collect(db, clinic, user, order_id):
    """The specimen is taken. The test's price is copied onto the order and put on the account when it is above zero."""
    cid = clinic["id"]
    _begin(db)
    row = _must_find(db, cid, order_id)
    if row["status"] != "ordered":
        raise LabError("That test has already been collected or is closed.")
    test = get_test(db, cid, row["test_id"])
    price = test["price_p"]
    today = _today(clinic).isoformat()
    proc_id = None
    if price:
        periodlock.check(db, clinic, today, LabError)
        proc_id = db.execute(
            """INSERT INTO procedures(clinic_id, patient_id, code_id, status, fee_p, planned_on, done_on, created_by)
               VALUES (?,?,?,'done',?,?,?,?)""", (cid, row["patient_id"], _code(db, cid), price, today, today, user["id"])).lastrowid
    db.execute("""UPDATE lab_orders SET status = 'collected', price_p = ?, procedure_id = ?, collected_by = ?, collected_at = datetime('now')
                  WHERE id = ? AND clinic_id = ?""", (price, proc_id, user["id"], row["id"], cid))
    audit.log(db, cid, user["id"], "lab.collect", "patient", row["patient_id"])


def _value(text, low, high):
    text = text.strip() if isinstance(text, str) else ""
    if not text:
        raise LabError("Enter the result.")
    if len(text) > 40:
        raise LabError("The result is too long.")
    return text, flag(low, high, text)


def enter(db, clinic, user, order_id, value):
    """Enter the result. The limits and unit in force are copied onto the order, and a number is flagged."""
    cid = clinic["id"]
    _begin(db)
    row = _must_find(db, cid, order_id)
    if row["status"] != "collected":
        raise LabError("The specimen must be collected before a result is entered.")
    test = get_test(db, cid, row["test_id"])
    person = db.execute("SELECT gender, dob FROM patients WHERE id = ?", (row["patient_id"],)).fetchone()
    low, high, range_id = limits_for(db, cid, test, person, _today(clinic))
    value, fl = _value(value, low, high)
    critical = beyond(test["crit_low"], test["crit_high"], value)
    db.execute("""UPDATE lab_orders SET status = 'resulted', result_value = ?, flag = ?, ref_low = ?, ref_high = ?, result_unit = ?,
                  result_by = ?, result_at = datetime('now'), range_id = ?, crit_low = ?, crit_high = ?, critical = ?
                  WHERE id = ? AND clinic_id = ?""",
               (value, fl, low, high, test["unit"], user["id"], range_id, test["crit_low"], test["crit_high"], 1 if critical else 0, row["id"], cid))
    if critical:
        _alert(db, cid, row, value)
    audit.log(db, cid, user["id"], "lab.result", "patient", row["patient_id"])
    if critical:
        audit.log(db, cid, user["id"], "lab.critical", "patient", row["patient_id"])


def verify(db, clinic, user, order_id):
    """A different person from the one who entered the result checks it, and it becomes final."""
    cid = clinic["id"]
    _begin(db)
    row = _must_find(db, cid, order_id)
    if row["status"] != "resulted":
        raise LabError("There is no result waiting to be checked.")
    if row["result_by"] == user["id"]:
        raise LabError("A different person must check the result.")
    db.execute("UPDATE lab_orders SET status = 'verified', verified_by = ?, verified_at = datetime('now') WHERE id = ? AND clinic_id = ?",
               (user["id"], row["id"], cid))
    audit.log(db, cid, user["id"], "lab.verify", "patient", row["patient_id"])


def correct(db, clinic, user, order_id, value, reason):
    """A manager changes a result that has been entered. The value it replaces is kept, with the reason."""
    cid = clinic["id"]
    if user["role"] != "manager":
        raise LabError("Only a manager can correct a result.")
    _begin(db)
    row = _must_find(db, cid, order_id)
    if row["status"] not in ("resulted", "verified"):
        raise LabError("Only a result that has been entered can be corrected.")
    reason = reason.strip() if isinstance(reason, str) else ""
    if len(reason) < 3:
        raise LabError("Say why it is being corrected.")
    if len(reason) > 200:
        raise LabError("The reason is too long.")
    value, fl = _value(value, row["ref_low"], row["ref_high"])
    db.execute("""INSERT INTO lab_result_changes(clinic_id, order_id, old_value, old_flag, new_value, new_flag, reason, changed_by)
                  VALUES (?,?,?,?,?,?,?,?)""", (cid, row["id"], row["result_value"], row["flag"], value, fl, reason, user["id"]))
    critical = beyond(row["crit_low"], row["crit_high"], value)
    db.execute("UPDATE lab_orders SET result_value = ?, flag = ?, critical = ? WHERE id = ? AND clinic_id = ?",
               (value, fl, 1 if critical else 0, row["id"], cid))
    audit.log(db, cid, user["id"], "lab.correct", "patient", row["patient_id"])
    if critical and value != row["result_value"]:
        _alert(db, cid, row, value)
        audit.log(db, cid, user["id"], "lab.critical", "patient", row["patient_id"])


def cancel(db, clinic, user, order_id, reason=""):
    """Cancel a test that has no result yet. Before the specimen is taken anyone can; after it, a manager with a reason, and the charge is voided."""
    cid = clinic["id"]
    _begin(db)
    row = _must_find(db, cid, order_id)
    if row["status"] == "cancelled":
        raise LabError("That test is already cancelled.")
    if row["status"] in ("resulted", "verified"):
        raise LabError("A test with a result cannot be cancelled. Correct the result instead.")
    if row["status"] == "collected":
        if user["role"] != "manager":
            raise LabError("Only a manager can cancel a test after the specimen is collected.")
        reason = reason.strip() if isinstance(reason, str) else ""
        if len(reason) < 3:
            raise LabError("Say why it is being cancelled.")
        if row["procedure_id"]:
            work = db.execute("SELECT status FROM procedures WHERE id = ? AND clinic_id = ?", (row["procedure_id"], cid)).fetchone()
            if work and work["status"] == "done":
                try:
                    treatment.void(db, cid, user["id"], row["procedure_id"], reason)
                except treatment.TreatmentError as exc:
                    raise LabError(str(exc))
    db.execute("UPDATE lab_orders SET status = 'cancelled', cancelled_by = ?, cancelled_at = datetime('now') WHERE id = ? AND clinic_id = ?",
               (user["id"], row["id"], cid))
    audit.log(db, cid, user["id"], "lab.cancel", "patient", row["patient_id"])


# ------------------------------------------------------------------------------------------------------------------------------ lists
def worklist(db, clinic):
    """Orders still moving (waiting for the specimen, the result or the check): urgent first, then oldest."""
    cid = clinic["id"]
    rows = db.execute(
        """SELECT o.*, p.first_name, p.last_name, t.unit AS test_unit, t.ref_low AS test_low, t.ref_high AS test_high, t.specimen
           FROM lab_orders o JOIN patients p ON p.id = o.patient_id JOIN lab_tests t ON t.id = o.test_id
           WHERE o.clinic_id = ? AND p.clinic_id = ? AND o.status IN ('ordered','collected','resulted')
           ORDER BY CASE o.priority WHEN 'urgent' THEN 0 ELSE 1 END, o.id""", (cid, cid)).fetchall()
    return [dict(r, patient=f"{r['first_name']} {r['last_name']}") for r in rows]


def for_patient(db, cid, patient_id):
    """Every order for one person, newest first, with how many times its result was corrected."""
    return db.execute(
        """SELECT o.*, (SELECT COUNT(*) FROM lab_result_changes c WHERE c.order_id = o.id AND c.clinic_id = o.clinic_id) AS corrections,
                  t.unit AS test_unit, t.ref_low AS test_low, t.ref_high AS test_high, t.specimen
           FROM lab_orders o JOIN lab_tests t ON t.id = o.test_id WHERE o.clinic_id = ? AND o.patient_id = ? ORDER BY o.id DESC""",
        (cid, patient_id)).fetchall()


def changes(db, cid, order_id):
    """The corrections of one result, oldest first."""
    return db.execute("SELECT * FROM lab_result_changes WHERE clinic_id = ? AND order_id = ? ORDER BY id", (cid, order_id)).fetchall()


# ----------------------------------------------------------------------------------------------------------------------------- the printed report (0.112)
REPORT_DAYS = 30                                          # the report covers this many days, ending today, unless dates are given
REPORT_MAX_DAYS = 366


def _report_day(text):
    try:
        day = date.fromisoformat(text) if isinstance(text, str) else None
    except ValueError:
        day = None
    if day is None or day.isoformat() != text:
        raise LabError("Give both dates as 2026-12-31.")
    return day


def report(db, clinic, patient_id, start=None, end=None):
    """The checked results for one person whose check fell between two dates (both included), oldest first, as they go on a printed report:
    the test, the specimen, when it was taken, the value and unit, the limits used, the flag, whether it was critical or corrected, and who checked
    it and when. Results not checked yet are only counted: they are never printed, because they are not final."""
    from datetime import timedelta
    cid = clinic["id"]
    today = _today(clinic)
    last = today if end in (None, "") else _report_day(end)
    first = last - timedelta(days=REPORT_DAYS - 1) if start in (None, "") else _report_day(start)
    if first > last:
        raise LabError("The first date comes after the last.")
    if (last - first).days >= REPORT_MAX_DAYS:
        raise LabError("A report can cover up to 366 days.")
    rows = []
    for r in db.execute("""SELECT o.*, t.specimen, u.display_name AS verified_name,
                                  (SELECT COUNT(*) FROM lab_result_changes c WHERE c.order_id = o.id AND c.clinic_id = o.clinic_id) AS corrections
                           FROM lab_orders o JOIN lab_tests t ON t.id = o.test_id AND t.clinic_id = o.clinic_id LEFT JOIN users u ON u.id = o.verified_by
                           WHERE o.clinic_id = ? AND o.patient_id = ? AND o.status = 'verified' AND substr(o.verified_at, 1, 10) BETWEEN ? AND ?
                           ORDER BY o.verified_at, o.id""", (cid, patient_id, first.isoformat(), last.isoformat())).fetchall():
        r = dict(r)
        r["critical"] = beyond(r["crit_low"], r["crit_high"], r["result_value"])
        rows.append(r)
    waiting = db.execute("""SELECT COUNT(*) FROM lab_orders WHERE clinic_id = ? AND patient_id = ? AND status IN ('ordered','collected','resulted')""",
                         (cid, patient_id)).fetchone()[0]
    return {"start": first.isoformat(), "end": last.isoformat(), "rows": rows, "waiting": waiting, "printed_on": today.isoformat()}
