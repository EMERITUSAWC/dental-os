"""Laboratory quality control (version 0.78): control targets, runs judged by Westgard rules, and the hold on results.

A control material is run at one or more levels (low, normal, high). Each run is judged against that target's mean and standard
deviation and the runs before it: 1-3s, 2-2s, R-4s (across levels, same day), 4-1s and 10x reject the run; 1-2s only warns.
A test that has active targets holds its results until every active level has a run today and the latest run of each is not a reject.
A test with no targets is never held, so a lab switches this on test by test. A run is never edited or deleted."""
import re

from . import audit
from .timeutil import now_local

LEVELS = {"low": "Low", "normal": "Normal", "high": "High"}
STATUS = {"pass": "In control", "warn": "Warning", "fail": "Rejected"}
NUMBER = re.compile(r"^-?\d{1,7}(\.\d{1,6})?$")


class QcError(Exception):
    pass


def _stamp(clinic):
    return now_local(clinic["timezone"]).strftime("%Y-%m-%d %H:%M")


def _number(text, label):
    text = ("" if text is None else str(text)).strip().replace(",", ".")
    if not NUMBER.match(text):
        raise QcError(f"{label} must be a number such as 14 or 7.5.")
    return float(text)


# ---------------------------------------------------------------------------------------------------------------- targets
def targets(db, cid, active_only=True):
    sql = """SELECT t.*, x.code, x.name AS test_name, x.unit,
                    (SELECT status FROM lis_qc_runs r WHERE r.target_id = t.id ORDER BY r.id DESC LIMIT 1) AS last_status,
                    (SELECT run_at FROM lis_qc_runs r WHERE r.target_id = t.id ORDER BY r.id DESC LIMIT 1) AS last_run_at
             FROM lis_qc_targets t JOIN lis_tests x ON x.id = t.test_id AND x.clinic_id = t.clinic_id WHERE t.clinic_id = ?"""
    if active_only:
        sql += " AND t.active = 1"
    return db.execute(sql + " ORDER BY x.code, t.level, t.id", (cid,)).fetchall()


def get_target(db, cid, tid):
    return db.execute("SELECT * FROM lis_qc_targets WHERE id = ? AND clinic_id = ?", (tid, cid)).fetchone()


def save_target(db, clinic, user_id, test_id, level, lot, mean, sd):
    cid = clinic["id"]
    if level not in LEVELS:
        raise QcError("Pick low, normal or high.")
    if not db.execute("SELECT 1 FROM lis_tests WHERE id = ? AND clinic_id = ?", (test_id, cid)).fetchone():
        raise QcError("That test was not found.")
    lot = (lot or "").strip()[:40]
    if not lot:
        raise QcError("Enter the lot number of the control material.")
    mean_f, sd_f = _number(mean, "The target mean"), _number(sd, "The standard deviation")
    if sd_f <= 0:
        raise QcError("The standard deviation must be more than zero.")
    db.execute("UPDATE lis_qc_targets SET active = 0 WHERE clinic_id = ? AND test_id = ? AND level = ? AND active = 1", (cid, test_id, level))
    tid = db.execute("INSERT INTO lis_qc_targets(clinic_id, test_id, level, lot, mean, sd, active, created_at, created_by) VALUES (?,?,?,?,?,?,1,?,?)",
                     (cid, test_id, level, lot, mean_f, sd_f, _stamp(clinic), user_id)).lastrowid
    audit.log(db, cid, user_id, "lis.qc_target", "lis_qc_target", tid, f"{level}, lot {lot}")
    return tid


# ------------------------------------------------------------------------------------------------------------------ runs
def get_run(db, cid, rid):
    return db.execute("SELECT * FROM lis_qc_runs WHERE id = ? AND clinic_id = ?", (rid, cid)).fetchone()


def runs(db, cid, target_id, limit=30):
    return db.execute("SELECT r.*, u.display_name AS by_name FROM lis_qc_runs r LEFT JOIN users u ON u.id = r.run_by "
                      "WHERE r.clinic_id = ? AND r.target_id = ? ORDER BY r.id DESC LIMIT ?", (cid, target_id, limit)).fetchall()


def _judge(z, before, other_today):
    """(status, rule) for a new z-score, given the earlier z-scores of this target (oldest first) and the latest same-day z of other levels."""
    if abs(z) > 3:
        return "fail", "1-3s"
    if before and ((z > 2 and before[-1] > 2) or (z < -2 and before[-1] < -2)):
        return "fail", "2-2s"
    for oz in other_today:
        if (z > 2 and oz < -2) or (z < -2 and oz > 2):
            if abs(z - oz) > 4:
                return "fail", "R-4s"
    last4 = before[-3:] + [z]
    if len(last4) == 4 and (all(v > 1 for v in last4) or all(v < -1 for v in last4)):
        return "fail", "4-1s"
    last10 = before[-9:] + [z]
    if len(last10) == 10 and (all(v > 0 for v in last10) or all(v < 0 for v in last10)):
        return "fail", "10x"
    if abs(z) > 2:
        return "warn", "1-2s"
    return "pass", None


def record_run(db, clinic, user_id, target_id, value, note=None):
    cid = clinic["id"]
    t = get_target(db, cid, target_id)
    if not t or not t["active"]:
        raise QcError("That control target was not found, or it has been replaced by a newer lot.")
    v = _number(value, "The control result")
    if abs(v) > 1e7:
        raise QcError("That control result is too large to be right.")
    z = round((v - t["mean"]) / t["sd"], 4)
    before = [r["z"] for r in db.execute("SELECT z FROM lis_qc_runs WHERE target_id = ? ORDER BY id", (target_id,))]
    now = _stamp(clinic)
    other = [r["z"] for r in db.execute(
        """SELECT z FROM lis_qc_runs WHERE clinic_id = ? AND test_id = ? AND target_id != ? AND substr(run_at, 1, 10) = ? AND id IN
           (SELECT MAX(id) FROM lis_qc_runs WHERE clinic_id = ? AND test_id = ? AND substr(run_at, 1, 10) = ? GROUP BY target_id)""",
        (cid, t["test_id"], target_id, now[:10], cid, t["test_id"], now[:10]))]
    status, rule = _judge(z, before, other)
    rid = db.execute("""INSERT INTO lis_qc_runs(clinic_id, target_id, test_id, level, mean, sd, value, z, status, rule, note, run_at, run_by)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, target_id, t["test_id"], t["level"], t["mean"], t["sd"], v, z, status, rule, (note or "").strip()[:200] or None, now, user_id)).lastrowid
    audit.log(db, cid, user_id, "lis.qc_run", "lis_qc_run", rid, f"{status}" + (f" ({rule})" if rule else ""))
    return rid


def chart(db, cid, target_id, n=20):
    """The last n runs oldest first, for the Levey-Jennings chart."""
    rows = db.execute("SELECT z, status, rule, value, run_at FROM lis_qc_runs WHERE clinic_id = ? AND target_id = ? ORDER BY id DESC LIMIT ?",
                      (cid, target_id, n)).fetchall()
    return [dict(r) for r in reversed(rows)]


# ------------------------------------------------------------------------------------------------------------------ hold
def hold_reason(db, clinic, test_id):
    """Why results for this test must wait, or None."""
    today = _stamp(clinic)[:10]
    for t in db.execute("SELECT * FROM lis_qc_targets WHERE clinic_id = ? AND test_id = ? AND active = 1 ORDER BY level", (clinic["id"], test_id)):
        last = db.execute("SELECT status, run_at FROM lis_qc_runs WHERE target_id = ? ORDER BY id DESC LIMIT 1", (t["id"],)).fetchone()
        name = LEVELS[t["level"]].lower()
        if last and last["status"] == "fail":
            return f"The {name} quality control run was rejected. Results for this test are held until a control run passes."
        if not last or last["run_at"][:10] != today:
            return f"Quality control has not been run today at the {name} level. Run it before entering results for this test."
    return None


def attention(db, clinic):
    today = _stamp(clinic)[:10]
    failed = due = 0
    for t in targets(db, clinic["id"]):
        if t["last_status"] == "fail":
            failed += 1
        elif not t["last_run_at"] or t["last_run_at"][:10] != today:
            due += 1
    return {"failed": failed, "due": due}
