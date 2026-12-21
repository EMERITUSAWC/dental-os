"""Surgical site infection checks (version 0.197).

After an operation, clinical staff record wound checks: the day, how the wound was seen (on the ward, at a clinic, or by phone) and the type
of surgical site infection found, as the CDC's National Healthcare Safety Network (NHSN) names them: superficial incisional, deep incisional,
or organ or space; or none. A dentist or a manager strikes out a check recorded by mistake.

A manager sets how many days after the operation the clinic follows each case, from 1 to 90. NHSN follows a case for 30 or 90 days,
depending on the kind of operation, counting the day of the operation as day 1. No number is built in; without a setting, nothing is due.

The board lists cases that have left the theatre and are inside that window with no check yet, and cases with an infection found. The report
counts operations in a range (by the day of the operation), how many were checked, and how many had an infection, by the worst type found;
the rate is the cases with an infection times 100 divided by the operations.

The audit trail says what happened, with how and the type, or the reason, never anything typed."""
from datetime import timedelta

from . import audit
from .billing import _begin
from .permissions import can_clinical, can_sign
from .timeutil import now_local, parse_date, parse_dt, to_str

TYPES = {"none": "No infection", "superficial": "Superficial incisional", "deep": "Deep incisional", "organ_space": "Organ or space"}
WORST = ("none", "superficial", "deep", "organ_space")            # from least to most serious
HOW = {"ward": "On the ward", "clinic": "At a clinic", "phone": "By phone"}
STRIKE_REASONS = {"wrong_case": "Recorded for the wrong case", "entered_in_error": "Entered in error"}
MAX_FOLLOW, MAX_DAYS = 90, 366


class WoundError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def get(db, cid, check_id):
    return db.execute("SELECT * FROM ssi_checks WHERE id = ? AND clinic_id = ?", (check_id, cid)).fetchone() if _id(check_id) else None


def _op_day(case):
    return parse_dt(case["started_at"]).date()


def check(db, clinic, user, case_id, checked_on, how, ssi_type, now=None):
    """Record a wound check for a case that has left the theatre. Returns its id."""
    cid, now = clinic["id"], _now(clinic, now)
    if not can_clinical(user):
        raise WoundError("Only clinical staff can record a wound check.")
    case = db.execute("SELECT * FROM theatre_cases WHERE id = ? AND clinic_id = ?", (case_id, cid)).fetchone() if _id(case_id) else None
    if not case:
        raise WoundError("That case was not found.")
    if case["status"] != "done" or not case["started_at"]:
        raise WoundError("A wound check is recorded once the person has left the theatre.")
    text = checked_on.strip() if isinstance(checked_on, str) else ""
    try:
        on = parse_date(text)
    except (TypeError, ValueError):
        raise WoundError("Give the date as 2026-12-31.")
    if on.isoformat() != text:
        raise WoundError("Give the date as 2026-12-31.")
    if on < _op_day(case):
        raise WoundError("The check cannot be before the operation.")
    if on > now.date():
        raise WoundError("The check cannot be in the future.")
    if not isinstance(how, str) or how not in HOW:
        raise WoundError("Pick how the wound was seen, from the list.")
    if not isinstance(ssi_type, str) or ssi_type not in TYPES:
        raise WoundError("Pick the type of infection found, or none, from the list.")
    _begin(db)
    new = db.execute("""INSERT INTO ssi_checks(clinic_id, case_id, patient_id, checked_on, how, ssi_type, recorded_by, recorded_at)
                        VALUES (?,?,?,?,?,?,?,?)""", (cid, case["id"], case["patient_id"], on.isoformat(), how, ssi_type, user["id"], to_str(now))).lastrowid
    audit.log(db, cid, user["id"], "ssi.check", "patient", case["patient_id"], how + "/" + ssi_type)
    return new


def strike(db, clinic, user, check_id, reason, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    if not can_sign(user):
        raise WoundError("Only a dentist or a manager can strike out a wound check.")
    row = get(db, cid, check_id)
    if not row:
        raise WoundError("That check was not found.")
    if row["void_reason"]:
        raise WoundError("That check is already struck out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise WoundError("Pick the reason for striking it out, from the list.")
    _begin(db)
    db.execute("UPDATE ssi_checks SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ?", (reason, to_str(now), user["id"], row["id"]))
    audit.log(db, cid, user["id"], "ssi.strike", "patient", row["patient_id"], reason)


def set_follow_days(db, clinic, user, days, now=None):
    """How many days after the operation the clinic follows each case; blank takes the setting off."""
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise WoundError("Only a manager can set how long cases are followed.")
    text = days.strip() if isinstance(days, str) else None
    _begin(db)
    if text == "":
        db.execute("DELETE FROM ssi_settings WHERE clinic_id = ?", (cid,))
    else:
        if text is None or not (text.isascii() and text.isdigit()) or not 1 <= int(text) <= MAX_FOLLOW:
            raise WoundError("Give the days as a whole number from 1 to 90, or leave it blank.")
        db.execute("""INSERT INTO ssi_settings(clinic_id, follow_days) VALUES (?,?)
                      ON CONFLICT(clinic_id) DO UPDATE SET follow_days = excluded.follow_days""", (cid, int(text)))
    audit.log(db, cid, user["id"], "ssi.days", "clinic", cid, text or "none")


def follow_days(db, cid):
    row = db.execute("SELECT follow_days FROM ssi_settings WHERE clinic_id = ?", (cid,)).fetchone()
    return row["follow_days"] if row else None


def for_case(db, cid, case_id):
    return [dict(r) for r in db.execute("""SELECT k.*, u.display_name FROM ssi_checks k JOIN users u ON u.id = k.recorded_by
                                           WHERE k.clinic_id = ? AND k.case_id = ? ORDER BY k.checked_on DESC, k.id DESC""", (cid, case_id)).fetchall()]


def _worst(types):
    return max(types, key=WORST.index) if types else None


def _done_cases(db, cid, where, args):
    return db.execute(f"""SELECT c.id, c.patient_id, c.procedure_name, c.started_at, p.first_name, p.last_name FROM theatre_cases c
                          JOIN patients p ON p.id = c.patient_id
                          WHERE c.clinic_id = ? AND c.status = 'done' AND c.started_at IS NOT NULL AND {where}
                          ORDER BY c.started_at, c.id""", (cid, *args)).fetchall()


def _types_by_case(db, cid, ids):
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    out = {}
    for r in db.execute(f"SELECT case_id, ssi_type FROM ssi_checks WHERE clinic_id = ? AND void_reason = '' AND case_id IN ({marks})", (cid, *ids)).fetchall():
        out.setdefault(r["case_id"], []).append(r["ssi_type"])
    return out


def board(db, clinic, now=None):
    """Cases inside the follow-up window with no check yet, and cases with an infection found in that window."""
    cid, now = clinic["id"], _now(clinic, now)
    days = follow_days(db, cid)
    if days is None:
        return {"days": None, "due": [], "infections": []}
    first = (now.date() - timedelta(days=days - 1)).isoformat()
    rows = _done_cases(db, cid, "substr(c.started_at, 1, 10) BETWEEN ? AND ?", (first, now.date().isoformat()))
    types = _types_by_case(db, cid, [r["id"] for r in rows])
    due, infections = [], []
    for r in rows:
        n = (now.date() - _op_day(r)).days + 1
        found = types.get(r["id"])
        if not found:
            due.append(dict(r, day=n))
        elif _worst(found) != "none":
            infections.append(dict(r, day=n, case_id=r["id"], ssi_type=_worst(found)))
    return {"days": days, "due": due, "infections": infections}


def report(db, clinic, start, end):
    """Operations from the first day to the last: how many, how many checked, how many with an infection, by the worst type found."""
    cid = clinic["id"]
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise WoundError("Give both dates as 2026-12-31.")
    if first.isoformat() != start or last.isoformat() != end:
        raise WoundError("Give both dates as 2026-12-31.")
    if first > last:
        raise WoundError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise WoundError("Pick a range of one year or less.")
    rows = _done_cases(db, cid, "substr(c.started_at, 1, 10) BETWEEN ? AND ?", (start, end))
    types = _types_by_case(db, cid, [r["id"] for r in rows])
    by_type = {}
    for r in rows:
        w = _worst(types.get(r["id"], []))
        if w and w != "none":
            by_type[w] = by_type.get(w, 0) + 1
    infections = sum(by_type.values())
    return {"start": start, "end": end, "cases": len(rows), "checked": sum(1 for r in rows if types.get(r["id"])), "infections": infections,
            "rate": round(infections * 100 / len(rows), 1) if rows else None, "by_type": by_type}
