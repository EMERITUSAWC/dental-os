"""Antibiotic reviews on the ward (version 0.199).

An antibiotic started on the ward should be looked at again once the first results are back, to decide whether it is still needed, can be
narrowed, can move from a drip to tablets, or can stop. The CDC's Core Elements of Hospital Antibiotic Stewardship Programs call this an
antibiotic time-out. Here an antibiotic is a ward medicine whose drug is marked with a WHO AWaRe group on the stewardship page.

A manager sets after how many hours an antibiotic on the ward is due for review, from 1 to 168. No number is built in: the time is set by
each hospital's own policy (the CDC suggests 48 to 72 hours). Without a setting, nothing is marked due.

Clinical staff record a review of an antibiotic on the ward round: continue, narrow to another antibiotic, change from a drip to tablets, or
stop. The review records the decision; the change itself is made on the ward medicines page by the prescriber. After a review the time
counts again from the review. A dentist or a manager strikes out a review recorded by mistake, with a reason.

The board lists every antibiotic on the round for people who are here, with the hours since it started, the last review and a mark when a
review is due. The report gives, for a range of up to a year, the antibiotics started, how many were reviewed, how many within the set time,
and the reviews by decision. Struck-out reviews are left out.

The audit trail says what happened, with the decision or the reason, never anything typed."""
from datetime import timedelta

from . import audit
from .billing import _begin
from .permissions import can_clinical, can_sign
from .timeutil import now_local, parse_date, parse_dt, to_str

DECISIONS = {"continue": "Continue as it is", "narrow": "Narrow to another antibiotic", "iv_to_oral": "Change from a drip to tablets",
             "stop": "Stop"}
STRIKE_REASONS = {"wrong_person": "Recorded for the wrong person", "wrong_medicine": "Recorded on the wrong medicine",
                  "entered_in_error": "Entered in error"}
GROUPS = ("access", "watch", "reserve")
TIME_HELP = "Give the time as 2026-12-31 14:30."
MAX_HOURS, MAX_DAYS = 168, 366


class ReviewError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _when(text, now):
    if text is None or (isinstance(text, str) and not text.strip()):
        return now
    if not isinstance(text, str):
        raise ReviewError(TIME_HELP)
    text = text.strip().replace("T", " ")
    try:
        when = parse_dt(text)
    except ValueError:
        raise ReviewError(TIME_HELP)
    if to_str(when) != text:
        raise ReviewError(TIME_HELP)
    if when > now:
        raise ReviewError("The time cannot be in the future.")
    return when


_ORDERS = """SELECT o.*, i.name, i.strength, d.aware, v.status AS visit_status, p.first_name, p.last_name
             FROM ward_med_orders o JOIN prescription_items i ON i.id = o.prescription_item_id JOIN drugs d ON d.id = i.drug_id
             JOIN visits v ON v.id = o.visit_id JOIN patients p ON p.id = o.patient_id
             WHERE o.clinic_id = ? AND d.aware IN ('access','watch','reserve')"""


def antibiotic(db, cid, order_id):
    """A ward medicine order that is an antibiotic, or None."""
    if not _id(order_id):
        return None
    return db.execute(_ORDERS + " AND o.id = ?", (cid, order_id)).fetchone()


def get(db, cid, review_id):
    return db.execute("SELECT * FROM abx_reviews WHERE id = ? AND clinic_id = ?", (review_id, cid)).fetchone() if _id(review_id) else None


def review(db, clinic, user, order_id, decision, at=None, now=None):
    """Record a review of an antibiotic on the ward round. Returns its id."""
    cid, now = clinic["id"], _now(clinic, now)
    if not can_clinical(user):
        raise ReviewError("Only clinical staff can record an antibiotic review.")
    order = antibiotic(db, cid, order_id)
    if not order:
        raise ReviewError("That antibiotic was not found on the ward round.")
    if order["status"] != "active":
        raise ReviewError("That antibiotic is no longer on the round.")
    if not isinstance(decision, str) or decision not in DECISIONS:
        raise ReviewError("Pick the decision from the list.")
    when = _when(at, now)
    if when < parse_dt(order["starts_at"]):
        raise ReviewError("The review cannot be before the antibiotic started.")
    _begin(db)
    new = db.execute("""INSERT INTO abx_reviews(clinic_id, patient_id, order_id, decision, reviewed_at, reviewed_by) VALUES (?,?,?,?,?,?)""",
                     (cid, order["patient_id"], order["id"], decision, to_str(when), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "abx.review", "patient", order["patient_id"], decision)
    return new


def strike(db, clinic, user, review_id, reason, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    if not can_sign(user):
        raise ReviewError("Only a dentist or a manager can strike out a review.")
    row = get(db, cid, review_id)
    if not row:
        raise ReviewError("That review was not found.")
    if row["void_reason"]:
        raise ReviewError("That review is already struck out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise ReviewError("Pick the reason for striking it out, from the list.")
    _begin(db)
    db.execute("UPDATE abx_reviews SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ?", (reason, to_str(now), user["id"], row["id"]))
    audit.log(db, cid, user["id"], "abx.strike", "patient", row["patient_id"], reason)


def set_hours(db, clinic, user, hours, now=None):
    """After how many hours an antibiotic is due for review; blank takes the setting off."""
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise ReviewError("Only a manager can set when antibiotics are due for review.")
    text = hours.strip() if isinstance(hours, str) else None
    if text == "":
        _begin(db)
        db.execute("DELETE FROM abx_review_settings WHERE clinic_id = ?", (cid,))
    else:
        if text is None or not (text.isascii() and text.isdigit()) or not 1 <= int(text) <= MAX_HOURS:
            raise ReviewError("Give the hours as a whole number from 1 to 168, or leave it blank.")
        _begin(db)
        db.execute("""INSERT INTO abx_review_settings(clinic_id, hours) VALUES (?,?)
                      ON CONFLICT(clinic_id) DO UPDATE SET hours = excluded.hours""", (cid, int(text)))
    audit.log(db, cid, user["id"], "abx.hours", "clinic", cid, text or "none")


def hours(db, cid):
    row = db.execute("SELECT hours FROM abx_review_settings WHERE clinic_id = ?", (cid,)).fetchone()
    return row["hours"] if row else None


def reviews(db, cid, order_id):
    """The reviews of one order, oldest first, struck-out ones included."""
    return [dict(r) for r in db.execute("""SELECT r.*, u.display_name FROM abx_reviews r JOIN users u ON u.id = r.reviewed_by
                                           WHERE r.clinic_id = ? AND r.order_id = ? ORDER BY r.reviewed_at, r.id""", (cid, order_id)).fetchall()]


def _last(db, order_id):
    row = db.execute("""SELECT reviewed_at, decision FROM abx_reviews WHERE order_id = ? AND void_reason = ''
                        ORDER BY reviewed_at DESC, id DESC LIMIT 1""", (order_id,)).fetchone()
    return (row["reviewed_at"], row["decision"]) if row else (None, None)


def board(db, clinic, now=None):
    """Every antibiotic on the round for people who are here: hours since it started, the last review, and a mark when one is due."""
    cid, now = clinic["id"], _now(clinic, now)
    every = hours(db, cid)
    out = []
    for r in db.execute(_ORDERS + " AND o.status = 'active' AND v.status = 'in' ORDER BY o.starts_at, o.id", (cid,)).fetchall():
        last, decision = _last(db, r["id"])
        since = parse_dt(last or r["starts_at"])
        started = parse_dt(r["starts_at"])
        out.append(dict(r, hours_on=max(0, int((now - started).total_seconds() // 3600)), last_review=last, last_decision=decision,
                        due=every is not None and now >= since + timedelta(hours=every)))
    return out


def report(db, clinic, start, end):
    """Antibiotics started on the ward from the first day to the last: how many, how many reviewed, how many within the set time, and the
    reviews made in the range by decision."""
    cid = clinic["id"]
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise ReviewError("Give both dates as 2026-12-31.")
    if first.isoformat() != start or last.isoformat() != end:
        raise ReviewError("Give both dates as 2026-12-31.")
    if first > last:
        raise ReviewError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise ReviewError("Pick a range of one year or less.")
    every = hours(db, cid)
    started = db.execute(_ORDERS + " AND substr(o.starts_at, 1, 10) BETWEEN ? AND ?", (cid, start, end)).fetchall()
    reviewed = in_time = 0
    for o in started:
        row = db.execute("""SELECT MIN(reviewed_at) AS first_at FROM abx_reviews WHERE order_id = ? AND void_reason = ''""", (o["id"],)).fetchone()
        if row["first_at"]:
            reviewed += 1
            if every is not None and parse_dt(row["first_at"]) <= parse_dt(o["starts_at"]) + timedelta(hours=every):
                in_time += 1
    decisions = {r["decision"]: r["n"] for r in db.execute("""SELECT decision, COUNT(*) AS n FROM abx_reviews WHERE clinic_id = ?
                     AND void_reason = '' AND substr(reviewed_at, 1, 10) BETWEEN ? AND ? GROUP BY decision""", (cid, start, end)).fetchall()}
    return {"start": start, "end": end, "hours": every, "started": len(started), "reviewed": reviewed,
            "in_time": in_time if every is not None else None,
            "in_time_share": round(in_time * 100 / len(started), 1) if every is not None and started else None, "decisions": decisions}
