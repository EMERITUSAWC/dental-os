"""Infection alerts and isolation (version 0.188).

A manager keeps the clinic's own list of alert conditions (for example MRSA, tuberculosis or measles, as the clinic's infection prevention
team names them), each with the transmission-based precautions it needs. The precautions are the three in the CDC's Isolation Precautions
guideline: contact, droplet and airborne. No conditions are built in, because which organisms a hospital flags, and for how long, is set by
each country's and hospital's own infection prevention policy.

A manager also marks the beds that are single rooms or airborne infection isolation rooms. As the CDC's guidance says, a person on contact or
droplet precautions goes in a single room where one is available, and a person on airborne precautions in an airborne infection isolation room.

Clinical staff raise an alert on a person: the condition, the day it was identified, and how it is known (a laboratory result, a clinical
diagnosis, or known from another facility). A person has one open alert per condition. When it is raised during an inpatient stay, the alert
is linked to that stay. A dentist or a manager clears an alert with a reason, or strikes out one raised by mistake; both are kept.

The isolation board shows each person in a bed now with an open alert, the precautions needed, the room, and a mark when the room does not
suit. The report counts new alerts in a range by condition, split as the CDC's National Healthcare Safety Network (NHSN) does: identified
before calendar day 3 of the stay is present on admission, and on day 3 or later is hospital onset, the day of admission being day 1.

The audit trail says what happened, with the precautions, the source or the reason, never anything typed."""
from datetime import timedelta

from . import audit, patients as P
from .billing import _begin
from .permissions import can_clinical, can_sign
from .timeutil import now_local, parse_date, parse_dt, to_str

PRECAUTIONS = {"contact": "Contact", "droplet": "Droplet", "airborne": "Airborne"}
ROOMS = {"single": "Single room", "airborne": "Airborne infection isolation room"}
SUITABLE = {"contact": ("single", "airborne"), "droplet": ("single", "airborne"), "airborne": ("airborne",)}
SOURCES = {"lab": "Laboratory result", "clinical": "Clinical diagnosis", "elsewhere": "Known from another facility"}
CLEAR_REASONS = {"tests_negative": "Clearance tests negative", "treatment_done": "Treatment finished",
                 "policy_time": "Time set by the clinic's policy has passed", "other": "Other"}
STRIKE_REASONS = {"wrong_person": "Raised for the wrong person", "entered_in_error": "Entered in error", "duplicate": "Duplicate"}
MAX_NAME, MAX_DAYS = 60, 366
DATE_HELP = "Give the date as 2026-12-31."


class InfectionError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _manager(user, what):
    if not user or user["role"] != "manager":
        raise InfectionError(what)


def _date(text):
    if not isinstance(text, str):
        raise InfectionError(DATE_HELP)
    text = text.strip()
    try:
        value = parse_date(text)
    except (TypeError, ValueError):
        raise InfectionError(DATE_HELP)
    if value.isoformat() != text:
        raise InfectionError(DATE_HELP)
    return value


def _condition(db, cid, condition_id):
    row = db.execute("SELECT * FROM infection_conditions WHERE id = ? AND clinic_id = ?", (condition_id, cid)).fetchone() if _id(condition_id) else None
    if not row:
        raise InfectionError("That condition was not found. Pick one from the clinic's list.")
    return row


def add_condition(db, clinic, user, name, precaution, now=None):
    """Add an alert condition to the clinic's list. Returns its id."""
    cid = clinic["id"]
    _manager(user, "Only a manager can change the list of alert conditions.")
    name = " ".join(name.split()) if isinstance(name, str) else ""
    if not name:
        raise InfectionError("Give the condition a name.")
    if len(name) > MAX_NAME:
        raise InfectionError("Keep the name to 60 characters or fewer.")
    if not isinstance(precaution, str) or precaution not in PRECAUTIONS:
        raise InfectionError("Pick the precautions from the list: contact, droplet or airborne.")
    key = name.lower()
    if db.execute("SELECT 1 FROM infection_conditions WHERE clinic_id = ? AND name_key = ?", (cid, key)).fetchone():
        raise InfectionError("That condition is already on the list.")
    _begin(db)
    new = db.execute("INSERT INTO infection_conditions(clinic_id, name, name_key, precaution, created_by) VALUES (?,?,?,?,?)",
                     (cid, name, key, precaution, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "infection.condition", "infection_condition", new, precaution)
    return new


def set_condition_active(db, clinic, user, condition_id, active, now=None):
    cid = clinic["id"]
    _manager(user, "Only a manager can change the list of alert conditions.")
    row = _condition(db, cid, condition_id)
    _begin(db)
    db.execute("UPDATE infection_conditions SET active = ? WHERE id = ?", (1 if active else 0, row["id"]))
    audit.log(db, cid, user["id"], "infection.condition_active" if active else "infection.condition_inactive", "infection_condition", row["id"], "")


def conditions(db, cid, active_only=False):
    sql = "SELECT * FROM infection_conditions WHERE clinic_id = ?" + (" AND active = 1" if active_only else "") + " ORDER BY name_key, id"
    return [dict(r) for r in db.execute(sql, (cid,)).fetchall()]


def get(db, cid, alert_id):
    return db.execute("SELECT * FROM infection_alerts WHERE id = ? AND clinic_id = ?", (alert_id, cid)).fetchone() if _id(alert_id) else None


def _stay(db, cid, patient_id):
    """The inpatient stay going on for the person, if any."""
    return db.execute("""SELECT * FROM visits WHERE clinic_id = ? AND patient_id = ? AND visit_type = 'inpatient' AND status = 'in'
                         ORDER BY arrived_at DESC, id DESC""", (cid, patient_id)).fetchone()


def raise_alert(db, clinic, user, patient_id, condition_id, identified_on, source, now=None):
    """Put an alert on a person. Returns its id."""
    cid, now = clinic["id"], _now(clinic, now)
    if not can_clinical(user):
        raise InfectionError("Only clinical staff can raise an infection alert.")
    person = P.get(db, cid, patient_id) if _id(patient_id) else None
    if not person:
        raise InfectionError("That person was not found.")
    cond = _condition(db, cid, condition_id)
    if not cond["active"]:
        raise InfectionError("That condition is out of use. Pick another from the list.")
    on = _date(identified_on)
    if on > now.date():
        raise InfectionError("The day it was identified cannot be in the future.")
    if not isinstance(source, str) or source not in SOURCES:
        raise InfectionError("Pick how it is known, from the list.")
    if db.execute("""SELECT 1 FROM infection_alerts WHERE clinic_id = ? AND patient_id = ? AND condition_id = ? AND cleared_at IS NULL
                     AND void_reason = ''""", (cid, person["id"], cond["id"])).fetchone():
        raise InfectionError("This person already has an open alert for that condition.")
    stay = _stay(db, cid, person["id"])
    _begin(db)
    new = db.execute("""INSERT INTO infection_alerts(clinic_id, patient_id, condition_id, visit_id, identified_on, source, raised_at, raised_by)
                        VALUES (?,?,?,?,?,?,?,?)""", (cid, person["id"], cond["id"], stay["id"] if stay else None, on.isoformat(), source,
                                                       to_str(now), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "infection.alert", "patient", person["id"], cond["precaution"] + "/" + source)
    return new


def _open(db, cid, alert_id):
    row = get(db, cid, alert_id)
    if not row:
        raise InfectionError("That alert was not found.")
    if row["void_reason"]:
        raise InfectionError("That alert is struck out.")
    if row["cleared_at"]:
        raise InfectionError("That alert is already cleared.")
    return row


def clear(db, clinic, user, alert_id, reason, now=None):
    """The alert no longer applies: clearance tests, treatment or the clinic's policy. Kept on the record."""
    cid, now = clinic["id"], _now(clinic, now)
    if not can_sign(user):
        raise InfectionError("Only a dentist or a manager can clear an infection alert.")
    row = _open(db, cid, alert_id)
    if not isinstance(reason, str) or reason not in CLEAR_REASONS:
        raise InfectionError("Pick the reason for clearing it, from the list.")
    _begin(db)
    db.execute("UPDATE infection_alerts SET cleared_at = ?, cleared_by = ?, clear_reason = ? WHERE id = ?", (to_str(now), user["id"], reason, row["id"]))
    audit.log(db, cid, user["id"], "infection.clear", "patient", row["patient_id"], reason)


def strike(db, clinic, user, alert_id, reason, now=None):
    """An alert raised by mistake. Kept, but no longer counted."""
    cid, now = clinic["id"], _now(clinic, now)
    if not can_sign(user):
        raise InfectionError("Only a dentist or a manager can strike out an infection alert.")
    row = _open(db, cid, alert_id)
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise InfectionError("Pick the reason for striking it out, from the list.")
    _begin(db)
    db.execute("UPDATE infection_alerts SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ?", (reason, to_str(now), user["id"], row["id"]))
    audit.log(db, cid, user["id"], "infection.strike", "patient", row["patient_id"], reason)


def _status(row):
    return "struck" if row["void_reason"] else ("cleared" if row["cleared_at"] else "open")


def for_patient(db, cid, patient_id):
    """All of a person's alerts, open ones first, newest first within each."""
    rows = db.execute("""SELECT a.*, c.name, c.precaution FROM infection_alerts a JOIN infection_conditions c ON c.id = a.condition_id
                         WHERE a.clinic_id = ? AND a.patient_id = ? ORDER BY a.identified_on DESC, a.id DESC""", (cid, patient_id)).fetchall()
    out = [dict(r, status=_status(r)) for r in rows]
    order = {"open": 0, "cleared": 1, "struck": 2}
    return sorted(out, key=lambda r: order[r["status"]])


def open_for(db, cid, patient_ids):
    """The open alerts of each person named: {patient id: [alerts, by condition name]}."""
    ids = [p for p in patient_ids if _id(p)]
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    rows = db.execute(f"""SELECT a.*, c.name, c.precaution FROM infection_alerts a JOIN infection_conditions c ON c.id = a.condition_id
                          WHERE a.clinic_id = ? AND a.patient_id IN ({marks}) AND a.cleared_at IS NULL AND a.void_reason = ''
                          ORDER BY c.name_key, a.id""", (cid, *ids)).fetchall()
    out = {}
    for r in rows:
        out.setdefault(r["patient_id"], []).append(dict(r))
    return out


def set_room(db, clinic, user, bed_id, kind, now=None):
    """Mark a bed as a single room or an airborne infection isolation room; an empty kind takes the mark off."""
    cid = clinic["id"]
    _manager(user, "Only a manager can mark the isolation rooms.")
    bed = db.execute("SELECT * FROM beds WHERE id = ? AND clinic_id = ?", (bed_id, cid)).fetchone() if _id(bed_id) else None
    if not bed:
        raise InfectionError("That bed was not found.")
    if kind not in ROOMS and kind != "":
        raise InfectionError("Pick the kind of room from the list.")
    _begin(db)
    if kind:
        db.execute("""INSERT INTO isolation_rooms(clinic_id, bed_id, kind) VALUES (?,?,?)
                      ON CONFLICT(bed_id) DO UPDATE SET kind = excluded.kind""", (cid, bed["id"], kind))
    else:
        db.execute("DELETE FROM isolation_rooms WHERE clinic_id = ? AND bed_id = ?", (cid, bed["id"]))
    audit.log(db, cid, user["id"], "infection.room", "bed", bed["id"], kind or "none")


def room_kinds(db, cid):
    return {r["bed_id"]: r["kind"] for r in db.execute("SELECT bed_id, kind FROM isolation_rooms WHERE clinic_id = ?", (cid,)).fetchall()}


def rooms(db, cid):
    """Every bed in use, with its ward and its kind of room ('' for an ordinary bed)."""
    kinds = room_kinds(db, cid)
    rows = db.execute("""SELECT b.id, b.label, w.name AS ward FROM beds b JOIN wards w ON w.id = b.ward_id
                         WHERE b.clinic_id = ? AND b.active = 1 AND w.active = 1 ORDER BY w.name, b.label, b.id""", (cid,)).fetchall()
    return [dict(r, room=kinds.get(r["id"], "")) for r in rows]


def board(db, clinic, now=None):
    """Each person in a bed now with an open alert: the precautions needed, the room, and whether it suits. Rooms that do not suit first."""
    cid = clinic["id"]
    beds = db.execute("""SELECT s.visit_id, v.patient_id, p.first_name, p.last_name, b.id AS bed_id, b.label AS bed, w.name AS ward
                         FROM bed_stays s JOIN beds b ON b.id = s.bed_id JOIN wards w ON w.id = b.ward_id JOIN visits v ON v.id = s.visit_id
                         JOIN patients p ON p.id = v.patient_id
                         WHERE s.clinic_id = ? AND s.ended_at IS NULL ORDER BY w.name, b.label, b.id""", (cid,)).fetchall()
    alerts = open_for(db, cid, [r["patient_id"] for r in beds])
    kinds = room_kinds(db, cid)
    out = []
    for r in beds:
        mine = alerts.get(r["patient_id"])
        if not mine:
            continue
        needed = sorted({a["precaution"] for a in mine})
        room = kinds.get(r["bed_id"], "")
        out.append(dict(r, alerts=mine, precautions=needed, room=room, suitable=all(room in SUITABLE[p] for p in needed)))
    return sorted(out, key=lambda r: r["suitable"])


def report(db, clinic, start, end):
    """New alerts identified from the first day to the last, by condition, split by present on admission and hospital onset (NHSN)."""
    cid = clinic["id"]
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise InfectionError("Give both dates as 2026-12-31.")
    if first.isoformat() != start or last.isoformat() != end:
        raise InfectionError("Give both dates as 2026-12-31.")
    if first > last:
        raise InfectionError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise InfectionError("Pick a range of one year or less.")
    rows = db.execute("""SELECT a.*, c.name, c.name_key, v.arrived_at FROM infection_alerts a
                         JOIN infection_conditions c ON c.id = a.condition_id LEFT JOIN visits v ON v.id = a.visit_id
                         WHERE a.clinic_id = ? AND a.void_reason = '' AND a.identified_on BETWEEN ? AND ?
                         ORDER BY c.name_key, a.id""", (cid, start, end)).fetchall()
    by = {}
    for r in rows:
        x = by.setdefault(r["condition_id"], {"condition_id": r["condition_id"], "name": r["name"], "new": 0, "on_admission": 0,
                                              "hospital_onset": 0, "outside": 0, "cleared": 0})
        x["new"] += 1
        if r["cleared_at"]:
            x["cleared"] += 1
        if r["visit_id"] and r["arrived_at"]:
            admitted = parse_dt(r["arrived_at"]).date()
            day3 = admitted + timedelta(days=2)
            if parse_date(r["identified_on"]) >= day3:
                x["hospital_onset"] += 1
            else:
                x["on_admission"] += 1
        else:
            x["outside"] += 1
    out = list(by.values())
    return {"start": start, "end": end, "rows": out, "new": sum(x["new"] for x in out),
            "hospital_onset": sum(x["hospital_onset"] for x in out), "open": sum(x["new"] - x["cleared"] for x in out)}
