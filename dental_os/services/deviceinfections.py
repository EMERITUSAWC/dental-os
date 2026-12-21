"""Infections linked to lines and catheters (version 0.198).

Clinical staff record a bloodstream infection on a central line or PICC line (counted as a CLABSI, a central line-associated bloodstream
infection) or a urinary tract infection on a urinary catheter (counted as a CAUTI, a catheter-associated urinary tract infection), with the
date of the event. Whether the infection meets the full clinical definition is decided by the clinician; this step only keeps the timing rule
the CDC's NHSN uses for an infection linked to a device: on the date of the event the device had been in for more than two days in a row
(the day it went in is day 1), and it was still in on that day or the day before. One infection is kept per device. A dentist or a manager
strikes out a record made by mistake.

The report gives, for a range of up to a year, the infections, the device days (from the lines and catheters report) and the rate per 1,000
device days, as NHSN counts it: central lines and PICC lines together, and urinary catheters. Struck-out records are left out.

The audit trail says what happened, with the kind or the reason, never anything typed."""
from datetime import timedelta

from . import audit, devices as D
from .billing import _begin
from .permissions import can_clinical, can_sign
from .timeutil import now_local, parse_date, parse_dt, to_str

EVENTS = {"clabsi": "Central line-associated bloodstream infection", "cauti": "Catheter-associated urinary tract infection"}
DEVICE_EVENT = {"central_line": "clabsi", "picc": "clabsi", "urinary_catheter": "cauti"}
STRIKE_REASONS = {"wrong_device": "Recorded on the wrong device", "entered_in_error": "Entered in error", "not_confirmed": "Not confirmed"}
DATE_HELP = "Give the date as 2026-12-31."


class InfectionError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def get(db, cid, event_id):
    return db.execute("SELECT * FROM device_infections WHERE id = ? AND clinic_id = ?", (event_id, cid)).fetchone() if _id(event_id) else None


def record(db, clinic, user, device_id, event_on, now=None):
    """Record an infection linked to a line or catheter. Returns its id."""
    cid, now = clinic["id"], _now(clinic, now)
    if not can_clinical(user):
        raise InfectionError("Only clinical staff can record an infection linked to a device.")
    dev = D.get(db, cid, device_id)
    if not dev:
        raise InfectionError("That device was not found.")
    if dev["void_reason"]:
        raise InfectionError("That device record is struck out.")
    event = DEVICE_EVENT.get(dev["kind"])
    if not event:
        raise InfectionError("Only a central line, a PICC line or a urinary catheter is counted here.")
    if not isinstance(event_on, str):
        raise InfectionError(DATE_HELP)
    text = event_on.strip()
    try:
        on = parse_date(text)
    except (TypeError, ValueError):
        raise InfectionError(DATE_HELP)
    if on.isoformat() != text:
        raise InfectionError(DATE_HELP)
    if on > now.date():
        raise InfectionError("The date cannot be in the future.")
    put_in = parse_dt(dev["inserted_at"]).date()
    if on < put_in:
        raise InfectionError("The date cannot be before the device was put in.")
    if (on - put_in).days + 1 <= 2:
        raise InfectionError("It counts only from the third day the device was in (the day it went in is day 1), as NHSN counts it.")
    if dev["removed_at"] and parse_dt(dev["removed_at"]).date() < on - timedelta(days=1):
        raise InfectionError("It counts only if the device was still in on that day or the day before, as NHSN counts it.")
    if db.execute("SELECT 1 FROM device_infections WHERE device_id = ? AND void_reason = ''", (dev["id"],)).fetchone():
        raise InfectionError("An infection is already recorded for that device.")
    _begin(db)
    new = db.execute("""INSERT INTO device_infections(clinic_id, patient_id, device_id, event, event_on, recorded_by, recorded_at)
                        VALUES (?,?,?,?,?,?,?)""", (cid, dev["patient_id"], dev["id"], event, text, user["id"], to_str(now))).lastrowid
    audit.log(db, cid, user["id"], "dai.record", "patient", dev["patient_id"], event)
    return new


def strike(db, clinic, user, event_id, reason, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    if not can_sign(user):
        raise InfectionError("Only a dentist or a manager can strike out an infection record.")
    row = get(db, cid, event_id)
    if not row:
        raise InfectionError("That record was not found.")
    if row["void_reason"]:
        raise InfectionError("That record is already struck out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise InfectionError("Pick the reason for striking it out, from the list.")
    _begin(db)
    db.execute("UPDATE device_infections SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ?", (reason, to_str(now), user["id"], row["id"]))
    audit.log(db, cid, user["id"], "dai.strike", "patient", row["patient_id"], reason)


def for_devices(db, cid, device_ids):
    """The infection records on each device, newest first, struck-out ones included."""
    ids = [i for i in device_ids if _id(i)]
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    out = {}
    for r in db.execute(f"""SELECT e.*, u.display_name FROM device_infections e JOIN users u ON u.id = e.recorded_by
                            WHERE e.clinic_id = ? AND e.device_id IN ({marks}) ORDER BY e.event_on DESC, e.id DESC""", (cid, *ids)).fetchall():
        out.setdefault(r["device_id"], []).append(dict(r))
    return out


def report(db, clinic, start, end):
    """Infections, device days and the rate per 1,000 device days, for central lines (with PICC lines) and urinary catheters."""
    cid = clinic["id"]
    try:
        days = D.report(db, clinic, start, end)["days"]
    except D.DeviceError as exc:
        raise InfectionError(str(exc))
    counts = {}
    for r in db.execute("""SELECT event, COUNT(*) AS n FROM device_infections WHERE clinic_id = ? AND void_reason = ''
                           AND event_on BETWEEN ? AND ? GROUP BY event""", (cid, start, end)).fetchall():
        counts[r["event"]] = r["n"]
    rows = {}
    for event in EVENTS:
        n = counts.get(event, 0)
        d = sum(days.get(k, 0) for k, e in DEVICE_EVENT.items() if e == event)
        rows[event] = {"infections": n, "device_days": d, "rate": round(n * 1000 / d, 2) if d else None}
    return {"start": start, "end": end, "rows": rows}
