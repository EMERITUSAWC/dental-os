"""Lines and catheters (version 0.194).

Clinical staff record each invasive device put in a person during a visit that is going on (not an outpatient visit): a peripheral cannula,
a central venous line, a PICC line, a urinary catheter or another device, with where it is (as typed) and when it went in. They review it
(is it still needed, is the site all right) and record when it came out and why. A dentist or a manager strikes out a record made by mistake.

A manager sets how often each kind of device should be reviewed, from 1 to 168 hours. No numbers are built in: how often a line or catheter
is checked is set by each hospital's own policy. Without a setting, nothing is marked due.

The devices board lists every device in place in people who are here, with the days in place (counting the day it went in as day 1), the
last review, a mark when a review is due, and a mark when the last review said it is no longer needed. A device still in when the visit ended
is shown on the person's page as left in.

The report counts, for a range of up to a year: devices put in by kind, the days in place by kind (each calendar day on which a device was in
for any part of the day; a device still in counts up to the last day of the range), and removals by reason. Struck-out records are left out.

The audit trail says what happened, with the kind, the answer or the reason, never anything typed."""
from datetime import timedelta

from . import audit
from .billing import _begin
from .permissions import can_clinical, can_sign
from .timeutil import now_local, parse_date, parse_dt, to_str

KINDS = {"peripheral_cannula": "Peripheral cannula", "central_line": "Central venous line", "picc": "PICC line",
         "urinary_catheter": "Urinary catheter", "other": "Other device"}
REMOVAL_REASONS = {"not_needed": "No longer needed", "failed": "Blocked or not working", "suspected_infection": "Suspected infection",
                   "dislodged": "Came out by accident", "left": "The person is leaving", "other": "Other"}
STRIKE_REASONS = {"wrong_person": "Recorded for the wrong person", "entered_in_error": "Entered in error", "duplicate": "Duplicate"}
STATUS_WORDS = {"in": "In place", "removed": "Removed", "left_in": "Left in when the visit ended", "struck": "Struck out"}
MAX_SITE, MAX_HOURS, MAX_DAYS = 60, 168, 366
TIME_HELP = "Give the time as 2026-12-31 14:30."


class DeviceError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _when(text, now):
    """The time typed, or now when nothing was typed. Never in the future."""
    if text is None or (isinstance(text, str) and not text.strip()):
        return now
    if not isinstance(text, str):
        raise DeviceError(TIME_HELP)
    text = text.strip().replace("T", " ")
    try:
        when = parse_dt(text)
    except ValueError:
        raise DeviceError(TIME_HELP)
    if to_str(when) != text:
        raise DeviceError(TIME_HELP)
    if when > now:
        raise DeviceError("The time cannot be in the future.")
    return when


def get(db, cid, device_id):
    return db.execute("SELECT * FROM invasive_devices WHERE id = ? AND clinic_id = ?", (device_id, cid)).fetchone() if _id(device_id) else None


def insert(db, clinic, user, visit_id, kind, site, at=None, now=None):
    """Record a device put in during a visit that is going on. Returns its id."""
    cid, now = clinic["id"], _now(clinic, now)
    if not can_clinical(user):
        raise DeviceError("Only clinical staff can record a line or catheter.")
    visit = db.execute("SELECT * FROM visits WHERE id = ? AND clinic_id = ?", (visit_id, cid)).fetchone() if _id(visit_id) else None
    if not visit:
        raise DeviceError("That visit was not found.")
    if visit["visit_type"] == "outpatient":
        raise DeviceError("Lines and catheters are recorded for a stay, a day case or an emergency visit, not an outpatient visit.")
    if visit["status"] != "in":
        raise DeviceError("The person is not here on that visit.")
    if not isinstance(kind, str) or kind not in KINDS:
        raise DeviceError("Pick the kind of device from the list.")
    site = " ".join(site.split()) if isinstance(site, str) else ""
    if len(site) > MAX_SITE:
        raise DeviceError("Keep where it is to 60 characters or fewer.")
    when = _when(at, now)
    if visit["arrived_at"] and when < parse_dt(visit["arrived_at"]):
        raise DeviceError("The time cannot be before the person arrived.")
    _begin(db)
    new = db.execute("""INSERT INTO invasive_devices(clinic_id, patient_id, visit_id, kind, site, inserted_at, inserted_by) VALUES (?,?,?,?,?,?,?)""",
                     (cid, visit["patient_id"], visit["id"], kind, site, to_str(when), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "device.insert", "patient", visit["patient_id"], kind)
    return new


def _in_place(db, cid, device_id):
    row = get(db, cid, device_id)
    if not row:
        raise DeviceError("That device was not found.")
    if row["void_reason"]:
        raise DeviceError("That record is struck out.")
    if row["removed_at"]:
        raise DeviceError("That device is already out.")
    return row


def review(db, clinic, user, device_id, still_needed, site_ok, at=None, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    if not can_clinical(user):
        raise DeviceError("Only clinical staff can review a line or catheter.")
    row = _in_place(db, cid, device_id)
    when = _when(at, now)
    if when < parse_dt(row["inserted_at"]):
        raise DeviceError("The time cannot be before it was put in.")
    _begin(db)
    db.execute("INSERT INTO device_reviews(clinic_id, device_id, reviewed_at, still_needed, site_ok, reviewed_by) VALUES (?,?,?,?,?,?)",
               (cid, row["id"], to_str(when), 1 if still_needed else 0, 1 if site_ok else 0, user["id"]))
    audit.log(db, cid, user["id"], "device.review", "patient", row["patient_id"], "needed" if still_needed else "not_needed")


def remove(db, clinic, user, device_id, reason, at=None, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    if not can_clinical(user):
        raise DeviceError("Only clinical staff can record a line or catheter coming out.")
    row = _in_place(db, cid, device_id)
    if not isinstance(reason, str) or reason not in REMOVAL_REASONS:
        raise DeviceError("Pick the reason it came out, from the list.")
    when = _when(at, now)
    if when < parse_dt(row["inserted_at"]):
        raise DeviceError("The time cannot be before it was put in.")
    _begin(db)
    db.execute("UPDATE invasive_devices SET removed_at = ?, removed_by = ?, removal_reason = ? WHERE id = ?", (to_str(when), user["id"], reason, row["id"]))
    audit.log(db, cid, user["id"], "device.remove", "patient", row["patient_id"], reason)


def strike(db, clinic, user, device_id, reason, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    if not can_sign(user):
        raise DeviceError("Only a dentist or a manager can strike out a device record.")
    row = get(db, cid, device_id)
    if not row:
        raise DeviceError("That device was not found.")
    if row["void_reason"]:
        raise DeviceError("That record is already struck out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise DeviceError("Pick the reason for striking it out, from the list.")
    _begin(db)
    db.execute("UPDATE invasive_devices SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ?", (reason, to_str(now), user["id"], row["id"]))
    audit.log(db, cid, user["id"], "device.strike", "patient", row["patient_id"], reason)


def set_review_hours(db, clinic, user, kind, hours, now=None):
    """How often a kind of device should be reviewed, in hours; blank takes the setting off."""
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise DeviceError("Only a manager can set how often devices are reviewed.")
    if not isinstance(kind, str) or kind not in KINDS:
        raise DeviceError("Pick the kind of device from the list.")
    text = hours.strip() if isinstance(hours, str) else None
    if text == "":
        _begin(db)
        db.execute("DELETE FROM device_review_hours WHERE clinic_id = ? AND kind = ?", (cid, kind))
    else:
        if text is None or not (text.isascii() and text.isdigit()) or not 1 <= int(text) <= MAX_HOURS:
            raise DeviceError("Give the hours as a whole number from 1 to 168, or leave it blank.")
        _begin(db)
        db.execute("""INSERT INTO device_review_hours(clinic_id, kind, hours) VALUES (?,?,?)
                      ON CONFLICT(clinic_id, kind) DO UPDATE SET hours = excluded.hours""", (cid, kind, int(text)))
    audit.log(db, cid, user["id"], "device.hours", "clinic", cid, kind)


def review_hours(db, cid):
    return {r["kind"]: r["hours"] for r in db.execute("SELECT kind, hours FROM device_review_hours WHERE clinic_id = ?", (cid,)).fetchall()}


def reviews(db, cid, device_id):
    return db.execute("""SELECT r.*, u.display_name FROM device_reviews r JOIN users u ON u.id = r.reviewed_by
                         WHERE r.clinic_id = ? AND r.device_id = ? ORDER BY r.reviewed_at, r.id""", (cid, device_id)).fetchall()


def _status(row):
    if row["void_reason"]:
        return "struck"
    if row["removed_at"]:
        return "removed"
    return "in" if row["visit_status"] == "in" else "left_in"


def _rows(db, cid, where, args):
    return db.execute(f"""SELECT d.*, v.status AS visit_status, p.first_name, p.last_name,
                                 (SELECT r.reviewed_at FROM device_reviews r WHERE r.device_id = d.id ORDER BY r.reviewed_at DESC, r.id DESC LIMIT 1) AS last_review,
                                 (SELECT r.still_needed FROM device_reviews r WHERE r.device_id = d.id ORDER BY r.reviewed_at DESC, r.id DESC LIMIT 1) AS last_needed
                          FROM invasive_devices d JOIN visits v ON v.id = d.visit_id JOIN patients p ON p.id = d.patient_id
                          WHERE d.clinic_id = ? AND {where} ORDER BY d.inserted_at DESC, d.id DESC""", (cid, *args)).fetchall()


def for_visit(db, cid, visit_id):
    return [dict(r, status=_status(r)) for r in _rows(db, cid, "d.visit_id = ?", (visit_id,))]


def for_patient(db, cid, patient_id):
    """All of a person's devices, those in place first, newest first within each."""
    order = {"in": 0, "left_in": 1, "removed": 2, "struck": 3}
    return sorted([dict(r, status=_status(r)) for r in _rows(db, cid, "d.patient_id = ?", (patient_id,))], key=lambda r: order[r["status"]])


def board(db, clinic, now=None):
    """Every device in place in people who are here: days in place, last review, review due, and no longer needed. Oldest first."""
    cid, now = clinic["id"], _now(clinic, now)
    hours = review_hours(db, cid)
    out = []
    for r in reversed(_rows(db, cid, "d.removed_at IS NULL AND d.void_reason = '' AND v.status = 'in'", ())):
        since = parse_dt(r["last_review"] or r["inserted_at"])
        every = hours.get(r["kind"])
        out.append(dict(r, days=(now.date() - parse_dt(r["inserted_at"]).date()).days + 1,
                        due=every is not None and now >= since + timedelta(hours=every),
                        not_needed=r["last_needed"] == 0))
    return out


def report(db, clinic, start, end):
    """Devices put in by kind, days in place by kind and removals by reason, from the first day to the last."""
    cid = clinic["id"]
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise DeviceError("Give both dates as 2026-12-31.")
    if first.isoformat() != start or last.isoformat() != end:
        raise DeviceError("Give both dates as 2026-12-31.")
    if first > last:
        raise DeviceError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise DeviceError("Pick a range of one year or less.")
    rows = db.execute("""SELECT * FROM invasive_devices WHERE clinic_id = ? AND void_reason = '' AND substr(inserted_at, 1, 10) <= ?
                         AND (removed_at IS NULL OR substr(removed_at, 1, 10) >= ?)""", (cid, end, start)).fetchall()
    days, inserted, removed = {}, {}, {}
    for r in rows:
        a = max(parse_dt(r["inserted_at"]).date(), first)
        b = min(parse_dt(r["removed_at"]).date(), last) if r["removed_at"] else last
        days[r["kind"]] = days.get(r["kind"], 0) + (b - a).days + 1
        if first <= parse_dt(r["inserted_at"]).date() <= last:
            inserted[r["kind"]] = inserted.get(r["kind"], 0) + 1
        if r["removed_at"] and first <= parse_dt(r["removed_at"]).date() <= last:
            removed[r["removal_reason"]] = removed.get(r["removal_reason"], 0) + 1
    return {"start": start, "end": end, "days": days, "inserted": inserted, "removed": removed}
