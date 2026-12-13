"""Lab panels, reference ranges by sex and age, and critical result alerts (version 0.93).

Ranges. A test's own limits (0.84) suit most adults, but many tests have different normal values for men and women, and for children. A
manager can give a test ranges: for anyone, men or women, from one age (in whole years, counted in) to another (not counted in; empty means
no upper age). Two ranges for the same sex may not overlap, so there is never doubt which one applies. Which range is used for a result is
decided in services/labtests.py when the result is entered.

Panels. A panel is a named group of the clinic's tests ordered together, such as a full blood count or liver function tests. Ordering a
panel places one order for each of its active tests, at the same priority, marked with the panel. Each test keeps its own price and its
own result, check and correction, exactly as a single test. If any of the panel's tests is already waiting for the person, nothing is
ordered, so the person never ends up with half a panel.

Alerts. A result at or beyond a test's critical limits raises an alert. The alert stays open, at the top of the lab worklist and on the
person's lab page, until a clinician records who was told. That note is kept with the alert and never goes in the activity log.
Audit entries say what happened and never carry words typed by anyone. No web framework here."""
from decimal import Decimal

from . import audit
from .billing import _begin
from .labtests import LabError, _is_id, _limit, get_test, place

SEXES = {"any": "Anyone", "male": "Men", "female": "Women"}
RANGE_MESSAGE = "A range needs at least one limit, as numbers, and the low limit cannot be above the high one."
AGE_MESSAGE = "Ages are whole years from 0 to 130, and the upper age must be above the lower one."


def _age(text, upper=False):
    text = str(text).strip() if text is not None else ""
    if not text:
        if upper:
            return None
        return 0
    if not (text.isascii() and text.isdigit()) or int(text) > (131 if upper else 130):
        raise LabError(AGE_MESSAGE)
    return int(text)


# ------------------------------------------------------------------------------------------------------------------------------ ranges
def ranges(db, cid, test_id):
    return db.execute("SELECT * FROM lab_test_ranges WHERE clinic_id = ? AND test_id = ? ORDER BY sex, age_from, id", (cid, test_id)).fetchall()


def add_range(db, clinic, user_id, test_id, sex, age_from, age_to, low, high):
    cid = clinic["id"]
    test = get_test(db, cid, test_id)
    if not test:
        raise LabError("Pick a test from the clinic's list.")
    if sex not in SEXES:
        raise LabError("Pick who the range is for: anyone, men or women.")
    start, end = _age(age_from), _age(age_to, upper=True)
    if end is not None and end <= start:
        raise LabError(AGE_MESSAGE)
    try:
        low, high = _limit(low), _limit(high)
    except LabError:
        raise LabError(RANGE_MESSAGE)
    if (low is None and high is None) or (low is not None and high is not None and Decimal(low) > Decimal(high)):
        raise LabError(RANGE_MESSAGE)
    for r in ranges(db, cid, test["id"]):
        if r["sex"] != sex:
            continue
        r_end = r["age_to"] if r["age_to"] is not None else 1000
        if start < r_end and r["age_from"] < (end if end is not None else 1000):
            raise LabError("That age band overlaps another range for the same people. Change or remove that one first.")
    rid = db.execute("INSERT INTO lab_test_ranges(clinic_id, test_id, sex, age_from, age_to, ref_low, ref_high) VALUES (?,?,?,?,?,?,?)",
                     (cid, test["id"], sex, start, end, low, high)).lastrowid
    audit.log(db, cid, user_id, "lab.range.add", "lab_test", test["id"])
    return rid


def remove_range(db, clinic, user_id, range_id):
    cid = clinic["id"]
    row = db.execute("SELECT * FROM lab_test_ranges WHERE id = ? AND clinic_id = ?", (range_id, cid)).fetchone() if _is_id(range_id) else None
    if not row:
        raise LabError("That range was not found.")
    db.execute("DELETE FROM lab_test_ranges WHERE id = ?", (row["id"],))        # results already entered keep the limits copied onto them
    audit.log(db, cid, user_id, "lab.range.remove", "lab_test", row["test_id"])


# ------------------------------------------------------------------------------------------------------------------------------ panels
def panels(db, cid, active_only=False):
    rows = db.execute("SELECT * FROM lab_panels WHERE clinic_id = ?" + (" AND active = 1" if active_only else "") + " ORDER BY name, id",
                      (cid,)).fetchall()
    out = []
    for p in rows:
        tests = db.execute("""SELECT t.* FROM lab_panel_tests pt JOIN lab_tests t ON t.id = pt.test_id
                              WHERE pt.panel_id = ? ORDER BY pt.position, t.name""", (p["id"],)).fetchall()
        out.append(dict(p, tests=tests))
    return out


def get_panel(db, cid, panel_id):
    if not _is_id(panel_id):
        return None
    return db.execute("SELECT * FROM lab_panels WHERE id = ? AND clinic_id = ?", (panel_id, cid)).fetchone()


def save_panel(db, clinic, user_id, panel_id, code, name, test_ids, active=True):
    """Add a panel (panel_id None) or change one. test_ids in the order they should appear. Returns its id."""
    cid = clinic["id"]
    code = (code or "").strip().upper() if isinstance(code, str) else ""
    if not code or len(code) > 20:
        raise LabError("Enter a short code for the panel.")
    name = name.strip() if isinstance(name, str) else ""
    if not name or len(name) > 80:
        raise LabError("Enter the panel name.")
    ids = []
    for t in test_ids or []:
        try:
            t = int(t)
        except (TypeError, ValueError):
            raise LabError("Pick the panel's tests from the clinic's list.")
        if t not in ids:
            ids.append(t)
    if len(ids) < 2:
        raise LabError("A panel needs at least two tests.")
    if len(ids) > 40:
        raise LabError("A panel can hold at most 40 tests.")
    for t in ids:
        if not get_test(db, cid, t):
            raise LabError("Pick the panel's tests from the clinic's list.")
    if panel_id is not None and not get_panel(db, cid, panel_id):
        raise LabError("That panel was not found.")
    same = db.execute("SELECT id FROM lab_panels WHERE clinic_id = ? AND code = ?", (cid, code)).fetchone()
    if same and same["id"] != panel_id:
        raise LabError("That code is already used.")
    if panel_id is None:
        panel_id = db.execute("INSERT INTO lab_panels(clinic_id, code, name, active) VALUES (?,?,?,?)", (cid, code, name, 1 if active else 0)).lastrowid
    else:
        db.execute("UPDATE lab_panels SET code = ?, name = ?, active = ? WHERE id = ?", (code, name, 1 if active else 0, panel_id))
        db.execute("DELETE FROM lab_panel_tests WHERE panel_id = ?", (panel_id,))
    for pos, t in enumerate(ids):
        db.execute("INSERT INTO lab_panel_tests(clinic_id, panel_id, test_id, position) VALUES (?,?,?,?)", (cid, panel_id, t, pos))
    audit.log(db, cid, user_id, "lab.panel.save", "lab_panel", panel_id)
    return panel_id


def order_panel(db, clinic, user, patient_id, panel_id, priority="routine"):
    """Order every active test of a panel for one person. Returns the order ids. All or nothing."""
    cid = clinic["id"]
    panel = get_panel(db, cid, panel_id)
    if not panel or not panel["active"]:
        raise LabError("Pick a panel from the clinic's list.")
    tests = [t for t in db.execute("""SELECT t.* FROM lab_panel_tests pt JOIN lab_tests t ON t.id = pt.test_id
                                      WHERE pt.panel_id = ? ORDER BY pt.position""", (panel["id"],)) if t["active"]]
    if not tests:
        raise LabError("None of this panel's tests is in use.")
    _begin(db)
    ids = []
    try:
        for t in tests:
            try:
                oid = place(db, clinic, user, patient_id, t["id"], priority)
            except LabError as exc:
                if str(exc) == "That test is already waiting for this person.":
                    raise LabError("A test in this panel is already waiting for this person, so the panel was not ordered.")
                raise
            db.execute("UPDATE lab_orders SET panel_id = ? WHERE id = ?", (panel["id"], oid))
            ids.append(oid)
    except LabError:
        db.rollback()
        raise
    audit.log(db, cid, user["id"], "lab.panel.order", "patient", patient_id)
    return ids


# ------------------------------------------------------------------------------------------------------------------------------ alerts
def alerts(db, cid, patient_id=None, open_only=True):
    sql = """SELECT a.*, o.test_name, o.result_unit, o.crit_low, o.crit_high, p.first_name, p.last_name
             FROM lab_alerts a JOIN lab_orders o ON o.id = a.order_id JOIN patients p ON p.id = a.patient_id WHERE a.clinic_id = ?"""
    args = [cid]
    if patient_id is not None:
        sql += " AND a.patient_id = ?"
        args.append(patient_id)
    if open_only:
        sql += " AND a.acknowledged_at IS NULL"
    return db.execute(sql + " ORDER BY a.id", args).fetchall()


def acknowledge(db, clinic, user, alert_id, told):
    """Record who was told about a critical result. The note is kept with the alert, never in the activity log."""
    cid = clinic["id"]
    row = db.execute("SELECT * FROM lab_alerts WHERE id = ? AND clinic_id = ?", (alert_id, cid)).fetchone() if _is_id(alert_id) else None
    if not row:
        raise LabError("That alert was not found.")
    if row["acknowledged_at"]:
        raise LabError("Someone has already recorded who was told.")
    told = " ".join(told.split()) if isinstance(told, str) else ""
    if len(told) < 3:
        raise LabError("Say who was told about the result, and how.")
    if len(told) > 200:
        raise LabError("Keep it to 200 characters.")
    db.execute("UPDATE lab_alerts SET told = ?, acknowledged_by = ?, acknowledged_at = datetime('now') WHERE id = ?", (told, user["id"], row["id"]))
    audit.log(db, cid, user["id"], "lab.alert_ack", "patient", row["patient_id"])
