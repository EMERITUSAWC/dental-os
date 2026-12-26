"""Blood glucose charts (version 0.248): finger-prick blood glucose readings for a person on a stay or in the emergency department.

Readings are in mmol/L, to one decimal place, from 1.0 to 40.0 (the same range the vital signs page takes); a ketone reading, when taken, is in
mmol/L from 0.0 to 9.9. Whether a reading is low or high is judged only against the range the clinic's manager sets here: nothing is set until
they do, and no number is suggested, because the right range depends on the person and on the clinic's own diabetes policy. A reading outside
the clinic's range needs a short note of what was done, and can carry the time of the recheck. Typed words stay with the record, never in the
activity log; anonymising a person clears them."""
from . import audit, permissions, visits as V
from .timeutil import now_local, parse_dt, to_str

VISIT_TYPES = ("inpatient", "day_case", "emergency")
LOW, HIGH = 10, 400                    # tenths of mmol/L
KETONE_HIGH = 99                       # tenths of mmol/L
MAX_ACTION = 120
FLAGS = {"low": "Below the clinic's range", "high": "Above the clinic's range", "in": "In the clinic's range"}
TIME_HELP = "Give the time as 2026-12-31 14:30."


class GlucoseError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _tenths(value, low, high, words):
    """A reading such as 5.6 or 12 as whole tenths (56, 120). At most one decimal place."""
    text = str(value).strip() if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""
    whole, _, frac = text.partition(".")
    if not whole.isdigit() or len(frac) > 1 or (frac and not frac.isdigit()) or (_ and not frac):
        raise GlucoseError(words)
    n = int(whole) * 10 + (int(frac) if frac else 0)
    if not low <= n <= high:
        raise GlucoseError(words)
    return n


def show(tenths):
    return None if tenths is None else f"{tenths // 10}.{tenths % 10}"


def settings(db, cid):
    return db.execute("SELECT low_tenths, high_tenths, set_at FROM glucose_settings WHERE clinic_id = ?", (cid,)).fetchone()


def save_range(db, clinic, user, low, high):
    if user["role"] != "manager":
        raise GlucoseError("Only a manager can set the clinic's blood glucose range.")
    words = "Give each end of the range in mmol/L, from 1.0 to 40.0, with at most one decimal place."
    lo, hi = _tenths(low, LOW, HIGH, words), _tenths(high, LOW, HIGH, words)
    if lo >= hi:
        raise GlucoseError("The low end must be below the high end.")
    cid = clinic["id"]
    if settings(db, cid):
        db.execute("UPDATE glucose_settings SET low_tenths = ?, high_tenths = ?, set_by = ?, set_at = datetime('now') WHERE clinic_id = ?",
                   (lo, hi, user["id"], cid))
    else:
        db.execute("INSERT INTO glucose_settings(clinic_id, low_tenths, high_tenths, set_by) VALUES (?,?,?,?)", (cid, lo, hi, user["id"]))
    audit.log(db, cid, user["id"], "settings.glucose_range", None, None, f"{show(lo)} to {show(hi)} mmol/L")


def flag(tenths, rng):
    if not rng:
        return None
    return "low" if tenths < rng["low_tenths"] else "high" if tenths > rng["high_tenths"] else "in"


def _when(value, now, words):
    try:
        return parse_dt(str(value).strip().replace("T", " ")[:16])
    except ValueError:
        raise GlucoseError(words)


def record(db, clinic, user, visit_id, glucose, ketones=None, action="", recheck_at=None, at=None, now=None):
    cid = clinic["id"]
    now = (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)
    if not permissions.can_clinical(user):
        raise GlucoseError("Only clinical staff can record blood glucose.")
    visit = V.get(db, cid, visit_id) if _id(visit_id) else None
    if not visit or visit["visit_type"] not in VISIT_TYPES or visit["status"] != "in":
        raise GlucoseError("Pick a stay or an emergency visit that is going on.")
    g = _tenths(glucose, LOW, HIGH, "Give the blood glucose in mmol/L, from 1.0 to 40.0, with at most one decimal place.")
    k = None if ketones in (None, "") else _tenths(ketones, 0, KETONE_HIGH, "Give the ketones in mmol/L, from 0.0 to 9.9, or leave them empty.")
    action = " ".join(action.split()) if isinstance(action, str) else ""
    if len(action) > MAX_ACTION:
        raise GlucoseError(f"Keep the note of what was done to {MAX_ACTION} characters.")
    when = now if at in (None, "") else _when(at, now, TIME_HELP)
    if when > now:
        raise GlucoseError("The time cannot be in the future.")
    if when < parse_dt(visit["arrived_at"]):
        raise GlucoseError("The time cannot be before the visit began.")
    rng = settings(db, cid)
    f = flag(g, rng)
    if f in ("low", "high") and len(action) < 3:
        raise GlucoseError("This reading is outside the clinic's range. Say what was done, following the clinic's policy.")
    recheck = None
    if recheck_at not in (None, ""):
        recheck = _when(recheck_at, now, "Give the recheck time as 2026-12-31 14:30, or leave it empty.")
        if recheck <= when:
            raise GlucoseError("The recheck must be after this reading.")
    rid = db.execute("""INSERT INTO glucose_readings(clinic_id, patient_id, visit_id, taken_at, glucose_tenths, ketone_tenths, flag, low_tenths,
                        high_tenths, action, recheck_at, taken_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, visit["patient_id"], visit["id"], to_str(when), g, k, f, rng["low_tenths"] if rng else None,
                      rng["high_tenths"] if rng else None, action, to_str(recheck) if recheck else None, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "glucose.record", "visit", visit["id"], f"{show(g)} mmol/L" + (f", {f}" if f else ""))
    return rid


def for_visit(db, cid, visit_id):
    return [dict(r, glucose=show(r["glucose_tenths"]), ketones=show(r["ketone_tenths"])) for r in
            db.execute("SELECT * FROM glucose_readings WHERE clinic_id = ? AND visit_id = ? ORDER BY taken_at, id", (cid, visit_id))]


def board(db, clinic, now=None):
    """Everyone on a stay or in the emergency department who has a reading, with their latest: outside the range first, then a recheck that
    is overdue, then the rest by time."""
    cid = clinic["id"]
    now = to_str((now or now_local(clinic["timezone"])).replace(second=0, microsecond=0))
    out = []
    for r in db.execute("""SELECT v.id AS visit_id, v.patient_id, p.first_name, p.last_name FROM visits v
                           JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                           WHERE v.clinic_id = ? AND v.status = 'in' AND v.visit_type IN ('inpatient','day_case','emergency')""", (cid,)):
        rows = for_visit(db, cid, r["visit_id"])
        if rows:
            last = rows[-1]
            out.append(dict(r, last=last, overdue=bool(last["recheck_at"] and last["recheck_at"] < now)))
    out.sort(key=lambda x: (0 if x["last"]["flag"] in ("low", "high") else 1 if x["overdue"] else 2, x["last"]["taken_at"]))
    return out
