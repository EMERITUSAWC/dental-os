"""Notices to the civil registry (version 0.140). Ghana's Registration of Births and Deaths Act, 2020 (Act 1027) asks the person in charge of a
health facility to notify the District Registrar of each birth in the facility within seven days of the birth (s.16(1)), and the practitioner in
charge to record each death and notify the District Registrar within seven days (s.23(1)). A foetal death (a stillbirth) is not a birth under the
Act (s.48); it is registered by the District Registrar on a written certificate signed by a registered medical practitioner or midwife (s.24, s.25).

This module keeps one standing notice for each live birth and each stillbirth recorded with a delivery, and for each death recorded as at this
facility: the date it was given, the registry office, and the registry's reference if one was given. It lists what is still to be notified with
the date it is due (seven days after the event), and counts, for any dates, how many were notified on time, late, or not at all.

Other countries set other limits; seven days is Ghana's and is kept in DUE_DAYS. Audit entries say what happened, never the reference."""
from datetime import date, timedelta

from . import audit, permissions
from .deathreview import _date, _today
from .deaths import DeathError, _is_id, _text
from .maternity import STRIKE_REASONS
from .timeutil import parse_date

KINDS = {"birth": "Birth", "foetal_death": "Stillbirth (foetal death)", "death": "Death"}
DUE_DAYS = 7
OFFICE_MAX, REFERENCE_MAX = 100, 40


def _case(db, cid, kind, case_id):
    """The birth or death a notice is for, and the day it happened."""
    if kind in ("birth", "foetal_death"):
        row = db.execute("""SELECT b.*, d.delivered_at FROM births b JOIN deliveries d ON d.id = b.delivery_id AND d.clinic_id = b.clinic_id
                            WHERE b.id = ? AND b.clinic_id = ?""", (case_id, cid)).fetchone() if _is_id(case_id) else None
        if not row or row["outcome"] != ("live" if kind == "birth" else "stillbirth"):
            raise DeathError("That birth was not found." if kind == "birth" else "That stillbirth was not found.")
        return row, date.fromisoformat(row["delivered_at"][:10])
    row = db.execute("SELECT * FROM deaths WHERE id = ? AND clinic_id = ? AND void_reason = ''", (case_id, cid)).fetchone() if _is_id(case_id) else None
    if not row or row["place"] != "here":
        raise DeathError("That death at this facility was not found.")
    return row, date.fromisoformat(row["died_at"][:10])


def record(db, clinic, user, kind, case_id, office, notified_on=None, reference="", now=None):
    """Record that a birth, stillbirth or death was notified to the registry. Returns the notice's id."""
    cid, today = clinic["id"], _today(clinic, now)
    if not isinstance(kind, str) or kind not in KINDS:
        raise DeathError("Pick what is being notified, from the list.")
    _, happened = _case(db, cid, kind, case_id)
    col = "death_id" if kind == "death" else "birth_id"
    if db.execute(f"SELECT 1 FROM civil_notices WHERE clinic_id = ? AND {col} = ? AND void_reason = ''", (cid, case_id)).fetchone():
        raise DeathError("This has already been notified. Strike the notice out first if it is wrong.")
    day = today if notified_on in (None, "") else _date(notified_on)
    if day > today:
        raise DeathError("The date cannot be in the future.")
    if day < happened:
        raise DeathError("The notice cannot be before the birth or death.")
    where = _text(office, OFFICE_MAX, "Keep the office to 100 characters or fewer.")
    if not where:
        raise DeathError("Say which registry office was notified.")
    ref = _text(reference, REFERENCE_MAX, "Keep the reference to 40 characters or fewer.")
    nid = db.execute(f"INSERT INTO civil_notices(clinic_id, kind, {col}, notified_on, office, reference, recorded_by) VALUES (?,?,?,?,?,?,?)",
                     (cid, kind, case_id, day.isoformat(), where, ref, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "civil_notice.record", "civil_notice", nid, kind)
    return nid


def strike(db, clinic, user, notice_id, reason, now=None):
    cid, today = clinic["id"], _today(clinic, now)
    if not permissions.can_sign(user):
        raise DeathError("Only a dentist or a manager can strike out a notice.")
    row = db.execute("SELECT * FROM civil_notices WHERE id = ? AND clinic_id = ?", (notice_id, cid)).fetchone() if _is_id(notice_id) else None
    if not row or row["void_reason"]:
        raise DeathError("That notice was not found.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise DeathError("Pick why it is struck out, from the list.")
    db.execute("UPDATE civil_notices SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ?",
               (reason, today.isoformat(), user["id"], notice_id, cid))
    audit.log(db, cid, user["id"], "civil_notice.strike", "civil_notice", notice_id, reason)


def _events(db, cid):
    """Every live birth, stillbirth and death at this facility, each with its standing notice if any, oldest first."""
    out = []
    for r in db.execute("""SELECT b.id, b.patient_id, b.baby_order, b.outcome, d.delivered_at AS at, p.first_name, p.last_name,
                                  n.id AS notice_id, n.notified_on, n.office, n.reference
                           FROM births b JOIN deliveries d ON d.id = b.delivery_id AND d.clinic_id = b.clinic_id
                           JOIN patients p ON p.id = b.patient_id AND p.clinic_id = b.clinic_id
                           LEFT JOIN civil_notices n ON n.clinic_id = b.clinic_id AND n.birth_id = b.id AND n.void_reason = ''
                           WHERE b.clinic_id = ?""", (cid,)):
        out.append(dict(r, kind="birth" if r["outcome"] == "live" else "foetal_death"))
    for r in db.execute("""SELECT x.id, x.patient_id, x.died_at AS at, p.first_name, p.last_name, n.id AS notice_id, n.notified_on, n.office, n.reference
                           FROM deaths x JOIN patients p ON p.id = x.patient_id AND p.clinic_id = x.clinic_id
                           LEFT JOIN civil_notices n ON n.clinic_id = x.clinic_id AND n.death_id = x.id AND n.void_reason = ''
                           WHERE x.clinic_id = ? AND x.void_reason = '' AND x.place = 'here'""", (cid,)):
        out.append(dict(r, kind="death"))
    for e in out:
        e["name"] = f"{e['first_name']} {e['last_name']}"
        e["on"] = date.fromisoformat(e["at"][:10])
        e["due"] = e["on"] + timedelta(days=DUE_DAYS)
        e["on_time"] = e["notified_on"] is not None and e["notified_on"] <= e["due"].isoformat()
    out.sort(key=lambda e: (e["at"], e["kind"], e["id"]))
    return out


def worklist(db, clinic, now=None):
    """What is still to be notified, oldest first, with the date it is due and whether it is overdue."""
    today = _today(clinic, now)
    waiting = [dict(e, overdue=today > e["due"]) for e in _events(db, clinic["id"]) if e["notice_id"] is None]
    return {"waiting": waiting, "overdue": sum(1 for e in waiting if e["overdue"])}


def for_case(db, clinic, kind, case_id):
    """The notices of one birth, stillbirth or death, the standing one first."""
    cid = clinic["id"]
    if not isinstance(kind, str) or kind not in KINDS:
        raise DeathError("Pick what is being notified, from the list.")
    case, happened = _case(db, cid, kind, case_id)
    col = "death_id" if kind == "death" else "birth_id"
    rows = [dict(r) for r in db.execute(f"SELECT * FROM civil_notices WHERE clinic_id = ? AND {col} = ? ORDER BY (void_reason = '') DESC, id DESC",
                                        (cid, case_id))]
    standing = [r for r in rows if not r["void_reason"]]
    return {"case": dict(case), "on": happened, "due": happened + timedelta(days=DUE_DAYS), "rows": rows, "standing": standing[0] if standing else None}


def report(db, clinic, start, end):
    """Births, stillbirths and deaths at this facility between two dates (at most two years apart): for each kind how many were notified within
    seven days, notified late, or not notified yet, and the ones notified, oldest first."""
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise DeathError("Give both dates as 2026-12-31.")
    if last < first:
        raise DeathError("The end date must not be before the start date.")
    if (last - first).days > 731:
        raise DeathError("Pick at most two years.")
    out = {k: {"events": 0, "on_time": 0, "late": 0, "not_yet": 0} for k in KINDS}
    given = []
    for e in _events(db, clinic["id"]):
        if not first <= e["on"] <= last:
            continue
        if e["notice_id"] is not None:
            given.append(e)
        c = out[e["kind"]]
        c["events"] += 1
        if e["notice_id"] is None:
            c["not_yet"] += 1
        elif e["on_time"]:
            c["on_time"] += 1
        else:
            c["late"] += 1
    return {"counts": out, "notices": given}
