"""Laboratory reagent lots and calibration (version 0.81).

A lab must show which reagent lot produced a result, that the lot was in date, and that the method was calibrated. A test with no reagent
lots and no calibration records is never held, so a lab switches this on test by test. Once a test has lots, results are held when none is
in date and active. Once it has a calibration, results are held when the latest one failed or its due date has passed. Each result records
the in-date lot used (earliest expiry first). Records are never edited or deleted; a lot can only be retired, with a reason."""
from datetime import date, timedelta

from . import audit
from .timeutil import now_local

SOON_DAYS = 30
OUTCOMES = {"pass": "Passed", "fail": "Failed"}
STATE = {"ok": "In date", "soon": "Expires soon", "expired": "Expired", "retired": "Retired"}


class ReagentError(Exception):
    pass


def _stamp(clinic):
    return now_local(clinic["timezone"]).strftime("%Y-%m-%d %H:%M")


def _day(text, message):
    try:
        return date.fromisoformat((text or "").strip())
    except ValueError:
        raise ReagentError(message) from None


def _test(db, cid, test_id):
    row = db.execute("SELECT * FROM lis_tests WHERE id = ? AND clinic_id = ?", (test_id, cid)).fetchone() if str(test_id).isdigit() or isinstance(test_id, int) else None
    if not row:
        raise ReagentError("That test was not found.")
    return row


def add_reagent(db, clinic, user_id, test_id, name, lot, expires_on):
    cid = clinic["id"]
    _test(db, cid, test_id)
    name, lot = (name or "").strip()[:100], (lot or "").strip()[:60]
    if not name:
        raise ReagentError("Write the reagent's name.")
    if not lot:
        raise ReagentError("Write the lot number.")
    exp = _day(expires_on, "Enter the expiry as a date.")
    today = now_local(clinic["timezone"]).date()
    if exp < today:
        raise ReagentError("That lot has already expired, so it cannot be added.")
    if db.execute("SELECT 1 FROM lis_reagents WHERE clinic_id = ? AND test_id = ? AND UPPER(lot) = ?", (cid, test_id, lot.upper())).fetchone():
        raise ReagentError("That lot is already on file for this test.")
    rid = db.execute("INSERT INTO lis_reagents(clinic_id, test_id, name, lot, expires_on, added_at, added_by) VALUES (?,?,?,?,?,?,?)",
                     (cid, test_id, name, lot, exp.isoformat(), _stamp(clinic), user_id)).lastrowid
    audit.log(db, cid, user_id, "lis.reagent_add", "lis_reagent", rid)
    return rid


def retire(db, clinic, user_id, rid, reason):
    cid = clinic["id"]
    row = db.execute("SELECT * FROM lis_reagents WHERE id = ? AND clinic_id = ?", (rid, cid)).fetchone()
    if not row:
        raise ReagentError("That reagent lot was not found.")
    if row["status"] != "active":
        raise ReagentError("That lot is already retired.")
    reason = (reason or "").strip()[:200]
    if not reason:
        raise ReagentError("Say why the lot is being retired.")
    db.execute("UPDATE lis_reagents SET status = 'retired', retired_at = ?, retired_by = ?, retire_reason = ? WHERE id = ? AND clinic_id = ?",
               (_stamp(clinic), user_id, reason, rid, cid))
    audit.log(db, cid, user_id, "lis.reagent_retire", "lis_reagent", rid)


def _state(row, today):
    if row["status"] != "active":
        return "retired"
    exp = date.fromisoformat(row["expires_on"])
    if exp < today:
        return "expired"
    return "soon" if exp <= today + timedelta(days=SOON_DAYS) else "ok"


def reagents(db, clinic):
    today = now_local(clinic["timezone"]).date()
    out = []
    for r in db.execute("SELECT r.*, t.name AS test_name FROM lis_reagents r JOIN lis_tests t ON t.id = r.test_id "
                        "WHERE r.clinic_id = ? ORDER BY r.expires_on, r.id", (clinic["id"],)):
        d = dict(r)
        d["state"] = _state(r, today)
        out.append(d)
    return out


def record_calibration(db, clinic, user_id, test_id, outcome, next_due, note):
    cid = clinic["id"]
    _test(db, cid, test_id)
    if outcome not in OUTCOMES:
        raise ReagentError("Pick passed or failed.")
    due = None
    if (next_due or "").strip():
        d = _day(next_due, "Enter the next due date as a date.")
        if d < now_local(clinic["timezone"]).date():
            raise ReagentError("The next calibration date cannot be in the past.")
        due = d.isoformat()
    cal = db.execute("INSERT INTO lis_calibrations(clinic_id, test_id, done_at, done_by, outcome, next_due, note) VALUES (?,?,?,?,?,?,?)",
                     (cid, test_id, _stamp(clinic), user_id, outcome, due, (note or "").strip()[:200])).lastrowid
    audit.log(db, cid, user_id, "lis.calibration", "lis_calibration", cal)
    return cal


def calibrations(db, cid, limit=30):
    return db.execute("SELECT c.*, t.name AS test_name, u.display_name AS by_name FROM lis_calibrations c JOIN lis_tests t ON t.id = c.test_id "
                      "LEFT JOIN users u ON u.id = c.done_by WHERE c.clinic_id = ? ORDER BY c.id DESC LIMIT ?", (cid, limit)).fetchall()


def _latest_calibration(db, cid, test_id):
    return db.execute("SELECT * FROM lis_calibrations WHERE clinic_id = ? AND test_id = ? ORDER BY id DESC LIMIT 1", (cid, test_id)).fetchone()


def _usable_lot(db, clinic, test_id):
    today = now_local(clinic["timezone"]).date().isoformat()
    return db.execute("SELECT * FROM lis_reagents WHERE clinic_id = ? AND test_id = ? AND status = 'active' AND expires_on >= ? "
                      "ORDER BY expires_on, id LIMIT 1", (clinic["id"], test_id, today)).fetchone()


def hold_reason(db, clinic, test_id):
    """Why results for this test must wait because of reagent or calibration, or None."""
    cid = clinic["id"]
    if db.execute("SELECT 1 FROM lis_reagents WHERE clinic_id = ? AND test_id = ? LIMIT 1", (cid, test_id)).fetchone() and not _usable_lot(db, clinic, test_id):
        return "Every reagent lot for this test is expired or retired. Add a lot that is in date before entering results."
    cal = _latest_calibration(db, cid, test_id)
    if cal:
        if cal["outcome"] == "fail":
            return "The last calibration for this test failed. Results are held until a calibration passes."
        if cal["next_due"] and cal["next_due"] < now_local(clinic["timezone"]).date().isoformat():
            return "Calibration for this test is overdue. Record a new calibration before entering results."
    return None


def note_lot_used(db, clinic, item_id, test_id):
    lot = _usable_lot(db, clinic, test_id)
    if lot:
        db.execute("INSERT INTO lis_result_lots(clinic_id, item_id, reagent_id) VALUES (?,?,?)", (clinic["id"], item_id, lot["id"]))


def lots_for_order(db, cid, oid):
    return db.execute("SELECT i.name, r.lot, r.expires_on, r.id AS reagent_id FROM lis_result_lots u JOIN lis_order_items i ON i.id = u.item_id "
                      "JOIN lis_reagents r ON r.id = u.reagent_id WHERE u.clinic_id = ? AND i.order_id = ? ORDER BY u.id", (cid, oid)).fetchall()


def attention(db, clinic):
    today = now_local(clinic["timezone"]).date()
    expired = soon = 0
    for r in db.execute("SELECT expires_on FROM lis_reagents WHERE clinic_id = ? AND status = 'active'", (clinic["id"],)):
        s = _state({"status": "active", "expires_on": r["expires_on"]}, today)
        expired += s == "expired"
        soon += s == "soon"
    bad = 0
    for t in db.execute("SELECT DISTINCT test_id FROM lis_calibrations WHERE clinic_id = ?", (clinic["id"],)):
        cal = _latest_calibration(db, clinic["id"], t["test_id"])
        if cal["outcome"] == "fail" or (cal["next_due"] and cal["next_due"] < today.isoformat()):
            bad += 1
    return {"expired": expired, "soon": soon, "calibration_bad": bad}
