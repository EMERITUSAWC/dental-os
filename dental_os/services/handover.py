"""Nursing shift handover for a ward, in a set order, signed by the person taking over (version 0.164).

Handover between shifts is where information is lost. Structured handover, using a set order such as ISBAR (identify, situation, background,
assessment, recommendation), is the tool most often recommended (Eggins and Slade, Journal of Public Health Research, 2015; the Australian
Commission on Safety and Quality in Health Care's OSSIE guide to clinical handover improvement).

Here the member of clinical staff going off shift starts a handover for a ward and writes an entry for each person in a bed there: the person is
identified by the record and the bed; then the situation, the assessment and the recommendation (what the next shift should do), with optional
background. The handover can be given only when everyone in a bed on the ward has an entry. A different member of clinical staff accepts it, and
from then it cannot change. Each ward has at most one handover open at a time: a new one starts only once the last one is accepted.
The list shows handovers being written and handovers given but not accepted. The report gives, for a range of days, the handovers given, how many
were accepted, the median minutes from giving to accepting, and how many are still waiting. The words written stay with the handover, never in
the activity log, and anonymising a person clears their entries."""
from statistics import median

from . import audit, permissions
from .timeutil import now_local, parse_date, parse_dt, to_str

PARTS = {"situation": "Situation", "background": "Background", "assessment": "Assessment", "recommendation": "Recommendation"}
REQUIRED = ("situation", "assessment", "recommendation")
MAX_PART = 300


class HandoverError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _clinical(user):
    if not permissions.can_clinical(user):
        raise HandoverError("Only clinical staff can write or accept a handover.")


def _words(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


def people(db, cid, ward_id):
    """Everyone in a bed on the ward now, by bed."""
    return db.execute("""SELECT b.label AS bed, v.id AS visit_id, v.patient_id, p.first_name, p.last_name, p.dob
                         FROM bed_stays s JOIN beds b ON b.id = s.bed_id AND b.clinic_id = s.clinic_id
                         JOIN visits v ON v.id = s.visit_id AND v.clinic_id = s.clinic_id
                         JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                         WHERE s.clinic_id = ? AND b.ward_id = ? AND s.ended_at IS NULL AND v.status = 'in' ORDER BY b.label, b.id""",
                      (cid, ward_id)).fetchall()


def _ward(db, cid, ward_id):
    row = db.execute("SELECT * FROM wards WHERE id = ? AND clinic_id = ?", (ward_id, cid)).fetchone() if _id(ward_id) else None
    if not row:
        raise HandoverError("That ward was not found.")
    return row


def _get(db, cid, handover_id):
    row = db.execute("SELECT * FROM shift_handovers WHERE id = ? AND clinic_id = ?", (handover_id, cid)).fetchone() if _id(handover_id) else None
    if not row:
        raise HandoverError("That handover was not found.")
    return row


def start(db, clinic, user, ward_id, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    ward = _ward(db, cid, ward_id)
    if not ward["active"]:
        raise HandoverError("That ward is not in use.")
    open_ = db.execute("SELECT status FROM shift_handovers WHERE clinic_id = ? AND ward_id = ? AND status IN ('draft','given')", (cid, ward["id"])).fetchone()
    if open_ and open_["status"] == "draft":
        raise HandoverError("A handover for this ward is already being written.")
    if open_:
        raise HandoverError("The last handover for this ward has not been accepted yet.")
    hid = db.execute("INSERT INTO shift_handovers(clinic_id, ward_id, status, started_by, started_at) VALUES (?,?, 'draft', ?,?)",
                     (cid, ward["id"], user["id"], to_str(now))).lastrowid
    audit.log(db, cid, user["id"], "handover.start", "ward", ward["id"], "")
    return hid


def write(db, clinic, user, handover_id, visit_id, situation, background, assessment, recommendation, now=None):
    """Write or rewrite the entry for one person in a bed on the ward. Only the person who started the handover, while it is being written."""
    cid = clinic["id"]
    _clinical(user)
    row = _get(db, cid, handover_id)
    if row["status"] != "draft":
        raise HandoverError("The handover has been given and can no longer change.")
    if row["started_by"] != user["id"]:
        raise HandoverError("Only the person who started the handover can write it.")
    here = {p["visit_id"]: p for p in people(db, cid, row["ward_id"])}
    if not _id(visit_id) or visit_id not in here:
        raise HandoverError("Pick a person in a bed on this ward.")
    parts = {"situation": _words(situation), "background": _words(background), "assessment": _words(assessment),
             "recommendation": _words(recommendation)}
    for name in REQUIRED:
        if len(parts[name]) < 3:
            raise HandoverError(MISSING[name])
    for name, text in parts.items():
        if len(text) > MAX_PART:
            raise HandoverError("Keep each part to 300 characters.")
    p = here[visit_id]
    db.execute("""INSERT INTO handover_entries(clinic_id, handover_id, patient_id, visit_id, bed, situation, background, assessment, recommendation)
                  VALUES (?,?,?,?,?,?,?,?,?)
                  ON CONFLICT (handover_id, visit_id) DO UPDATE SET bed = excluded.bed, situation = excluded.situation, background = excluded.background,
                  assessment = excluded.assessment, recommendation = excluded.recommendation""",
               (cid, row["id"], p["patient_id"], visit_id, p["bed"], parts["situation"], parts["background"], parts["assessment"], parts["recommendation"]))
    audit.log(db, cid, user["id"], "handover.entry", "visit", visit_id, "")


MISSING = {"situation": "Write the situation.", "assessment": "Write the assessment.", "recommendation": "Write the recommendation."}


def give(db, clinic, user, handover_id, now=None):
    """The handover is ready: everyone in a bed on the ward has an entry."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    row = _get(db, cid, handover_id)
    if row["status"] != "draft":
        raise HandoverError("The handover has already been given.")
    if row["started_by"] != user["id"]:
        raise HandoverError("Only the person who started the handover can give it.")
    done = {r[0] for r in db.execute("SELECT visit_id FROM handover_entries WHERE clinic_id = ? AND handover_id = ?", (cid, row["id"]))}
    waiting = [p for p in people(db, cid, row["ward_id"]) if p["visit_id"] not in done]
    if waiting:
        raise HandoverError("Write an entry for everyone in a bed on the ward first.")
    if not done:
        raise HandoverError("There is nobody to hand over on this ward.")
    db.execute("UPDATE shift_handovers SET status = 'given', given_at = ? WHERE id = ? AND clinic_id = ?", (to_str(max(now, parse_dt(row["started_at"]))),
                                                                                                        row["id"], cid))
    audit.log(db, cid, user["id"], "handover.give", "ward", row["ward_id"], "")


def accept(db, clinic, user, handover_id, now=None):
    """A different member of clinical staff takes over the ward and signs the handover."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    row = _get(db, cid, handover_id)
    if row["status"] == "draft":
        raise HandoverError("The handover has not been given yet.")
    if row["status"] == "accepted":
        raise HandoverError("The handover has already been accepted.")
    if row["started_by"] == user["id"]:
        raise HandoverError("The person taking over must be someone else.")
    db.execute("UPDATE shift_handovers SET status = 'accepted', received_by = ?, received_at = ? WHERE id = ? AND clinic_id = ?",
               (user["id"], to_str(max(now, parse_dt(row["given_at"]))), row["id"], cid))
    audit.log(db, cid, user["id"], "handover.accept", "ward", row["ward_id"], "")


def for_ward(db, cid, ward_id):
    """The handover being written or waiting for the next shift on a ward, with its entries, and the last one accepted."""
    current = db.execute("SELECT * FROM shift_handovers WHERE clinic_id = ? AND ward_id = ? AND status IN ('draft','given') ORDER BY id DESC LIMIT 1",
                         (cid, ward_id)).fetchone()
    last = db.execute("SELECT * FROM shift_handovers WHERE clinic_id = ? AND ward_id = ? AND status = 'accepted' ORDER BY received_at DESC, id DESC LIMIT 1",
                      (cid, ward_id)).fetchone()

    def entries(h):
        return db.execute("SELECT * FROM handover_entries WHERE clinic_id = ? AND handover_id = ? ORDER BY bed, id", (cid, h["id"])).fetchall() if h else []

    return {"current": current, "current_entries": entries(current), "last": last, "last_entries": entries(last)}


def waiting(db, clinic):
    """Handovers being written and handovers given but not accepted, on every ward."""
    return db.execute("""SELECT h.*, w.name AS ward_name, u.display_name AS started_name FROM shift_handovers h
                         JOIN wards w ON w.id = h.ward_id AND w.clinic_id = h.clinic_id LEFT JOIN users u ON u.id = h.started_by
                         WHERE h.clinic_id = ? AND h.status IN ('draft','given') ORDER BY h.started_at, h.id""", (clinic["id"],)).fetchall()


def report(db, clinic, start, end):
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise HandoverError("Give both dates as 2026-12-31.")
    if last < first:
        raise HandoverError("The end date must not be before the start date.")
    if (last - first).days > 366:
        raise HandoverError("Pick a range of one year or less.")
    rows = db.execute("SELECT * FROM shift_handovers WHERE clinic_id = ? AND given_at IS NOT NULL AND substr(given_at, 1, 10) BETWEEN ? AND ?",
                      (clinic["id"], first.isoformat(), last.isoformat())).fetchall()
    waits = [(parse_dt(r["received_at"]) - parse_dt(r["given_at"])).total_seconds() // 60 for r in rows if r["received_at"]]
    return {"given": len(rows), "accepted": len(waits), "median_minutes": median(waits) if waits else None, "waiting": len(rows) - len(waits)}
