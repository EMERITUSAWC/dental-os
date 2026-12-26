"""Wards and beds (version 0.81). A clinic sets up wards, and beds in them. A person who is here as an inpatient, a day case or an emergency
can be put in a bed, moved to another, and released from it.

The rules that keep the record honest: a bed holds one person at a time, a person has one bed at a time (the database refuses both even if
this code were bypassed), a bed or ward that is out of use cannot be given, a bed cannot be taken out of use while somebody is in it, an
outpatient visit does not use a bed, and a visit that finishes always releases its bed, at the minute the person left. From 0.222 a clinic
can require a bed that is let go to be marked clean before it is given again (services/bedclean.py).
Ward names are used once in a clinic and bed labels once in a ward, whatever the letter case.
Audit entries say what happened and never carry the names that were typed."""
from . import audit, bedclean, visitevents, visits as V
from datetime import timedelta

from .timeutil import now_local, parse_dt, to_str

KINDS = {"general": "General", "surgical": "Surgical", "maternity": "Maternity", "paediatric": "Paediatric", "intensive_care": "Intensive care",
         "day_unit": "Day unit", "emergency": "Emergency"}
CLOSE_REASONS = {"repair": "Repair or maintenance", "cleaning": "Deep cleaning", "infection": "Infection control",
                 "staffing": "Not enough staff", "other": "Another reason"}             # 0.206: why a bed is out of use
BED_TYPES = ("inpatient", "day_case", "emergency")          # outpatients are seen and go home, so they do not use a bed
MAX_NAME, MAX_LABEL, MAX_BEDS_AT_ONCE = 60, 20, 100
UNDO_MINUTES = 60                                              # 0.239: a bed step can be taken back for this long


class WardError(Exception):
    pass


def _now(clinic, now):
    return now or now_local(clinic["timezone"])


def _ward_name(value):
    value = value.strip() if isinstance(value, str) else ""
    if not value:
        raise WardError("Give the ward name.")
    if len(value) > MAX_NAME:                  # 60: the messages below are written out in full so each can be translated and checked
        raise WardError("Keep the ward name to 60 characters or fewer.")
    return value


def _bed_label(value):
    value = value.strip() if isinstance(value, str) else ""
    if not value:
        raise WardError("Give the bed label.")
    if len(value) > MAX_LABEL:                 # 20
        raise WardError("Keep the bed label to 20 characters or fewer.")
    return value


def get_ward(db, cid, wid):
    return db.execute("SELECT * FROM wards WHERE id = ? AND clinic_id = ?", (wid, cid)).fetchone() if isinstance(wid, int) else None


def get_bed(db, cid, bid):
    return db.execute("SELECT * FROM beds WHERE id = ? AND clinic_id = ?", (bid, cid)).fetchone() if isinstance(bid, int) else None


def _ward(db, clinic, wid):
    row = get_ward(db, clinic["id"], wid)
    if not row:
        raise WardError("That ward was not found.")
    return row


def _bed(db, clinic, bid):
    row = get_bed(db, clinic["id"], bid)
    if not row:
        raise WardError("That bed was not found.")
    return row


def _kind(kind):
    if kind not in KINDS:
        raise WardError("Pick the kind of ward from the list.")
    return kind


def _free_name(db, cid, name, own=None):
    if db.execute("SELECT 1 FROM wards WHERE clinic_id = ? AND lower(name) = lower(?) AND id != ?", (cid, name, own or 0)).fetchone():
        raise WardError("This clinic already has a ward with that name.")


def _free_label(db, wid, label):
    if db.execute("SELECT 1 FROM beds WHERE ward_id = ? AND lower(label) = lower(?)", (wid, label)).fetchone():
        raise WardError("That ward already has a bed with that label.")


def add_ward(db, clinic, user_id, name, kind):
    cid = clinic["id"]
    name, kind = _ward_name(name), _kind(kind)
    _free_name(db, cid, name)
    wid = db.execute("INSERT INTO wards(clinic_id, name, kind) VALUES (?,?,?)", (cid, name, kind)).lastrowid
    audit.log(db, cid, user_id, "ward.add", "ward", wid, kind)
    return wid


def update_ward(db, clinic, user_id, wid, name, kind):
    cid = clinic["id"]
    _ward(db, clinic, wid)
    name, kind = _ward_name(name), _kind(kind)
    _free_name(db, cid, name, own=wid)
    db.execute("UPDATE wards SET name = ?, kind = ? WHERE id = ? AND clinic_id = ?", (name, kind, wid, cid))
    audit.log(db, cid, user_id, "ward.update", "ward", wid, kind)


def _occupied_in(db, where, arg):
    return db.execute(f"""SELECT COUNT(*) FROM bed_stays s JOIN beds b ON b.id = s.bed_id WHERE s.ended_at IS NULL AND {where}""", (arg,)).fetchone()[0]


def set_ward_active(db, clinic, user_id, wid, active, reason="other", now=None):
    """Take a ward out of use or put it back. Since 0.207 each time out of use is kept with its reason, from when to when."""
    cid = clinic["id"]
    ward = _ward(db, clinic, wid)
    active = 1 if active else 0
    if not active and _occupied_in(db, "b.ward_id = ?", wid):
        raise WardError("Somebody is still in a bed on this ward. Move or release them first.")
    if not active and (not isinstance(reason, str) or reason not in CLOSE_REASONS):
        raise WardError("Pick the reason the ward is out of use, from the list.")
    stamp = to_str(_now(clinic, now).replace(second=0, microsecond=0))
    db.execute("UPDATE wards SET active = ? WHERE id = ? AND clinic_id = ?", (active, wid, cid))
    if not active and ward["active"]:
        db.execute("INSERT INTO ward_closures(clinic_id, ward_id, reason, closed_at, closed_by) VALUES (?,?,?,?,?)", (cid, wid, reason, stamp, user_id))
    if active and not ward["active"]:
        db.execute("""UPDATE ward_closures SET reopened_at = CASE WHEN closed_at > ? THEN closed_at ELSE ? END, reopened_by = ?
                      WHERE clinic_id = ? AND ward_id = ? AND reopened_at IS NULL""", (stamp, stamp, user_id, cid, wid))
    audit.log(db, cid, user_id, "ward.active", "ward", wid, "on" if active else "off")


def ward_closures(db, cid, wid=None):
    """0.207: the times wards were out of use, newest first (one ward's, or every ward's)."""
    sql = "SELECT * FROM ward_closures WHERE clinic_id = ?" + (" AND ward_id = ?" if wid is not None else "") + " ORDER BY closed_at DESC, id DESC"
    return [dict(r) for r in db.execute(sql, (cid, wid) if wid is not None else (cid,)).fetchall()]


def add_bed(db, clinic, user_id, wid, label):
    cid = clinic["id"]
    _ward(db, clinic, wid)
    label = _bed_label(label)
    _free_label(db, wid, label)
    bid = db.execute("INSERT INTO beds(clinic_id, ward_id, label) VALUES (?,?,?)", (cid, wid, label)).lastrowid
    audit.log(db, cid, user_id, "bed.add", "bed", bid)
    return bid


def add_beds(db, clinic, user_id, wid, prefix, count):
    """Add beds named prefix1, prefix2 ... prefixN. If any of those labels is taken already, none is added."""
    cid = clinic["id"]
    _ward(db, clinic, wid)
    try:
        count = int(str(count).strip())
    except (TypeError, ValueError):
        raise WardError("Say how many beds to add, from 1 to 100.")
    if not 1 <= count <= MAX_BEDS_AT_ONCE:
        raise WardError("Say how many beds to add, from 1 to 100.")
    prefix = (prefix or "").lstrip() if isinstance(prefix, str) or prefix is None else ""     # a space at the end is kept: "Bed " gives "Bed 1"
    labels = [f"{prefix}{n}" for n in range(1, count + 1)]
    if any(len(x) > MAX_LABEL for x in labels):
        raise WardError("Keep each bed label to 20 characters or fewer.")
    for label in labels:
        _free_label(db, wid, label)
    ids = [db.execute("INSERT INTO beds(clinic_id, ward_id, label) VALUES (?,?,?)", (cid, wid, label)).lastrowid for label in labels]
    audit.log(db, cid, user_id, "bed.add", "ward", wid, f"{count} beds")
    return ids


def set_bed_active(db, clinic, user_id, bid, active, reason="other", now=None):
    """Take a bed out of use or put it back. Since 0.206 each time out of use is kept with its reason, from when to when."""
    cid = clinic["id"]
    bed = _bed(db, clinic, bid)
    active = 1 if active else 0
    if not active and _occupied_in(db, "s.bed_id = ?", bid):
        raise WardError("Somebody is in this bed. Move or release them first.")
    if not active and (not isinstance(reason, str) or reason not in CLOSE_REASONS):
        raise WardError("Pick the reason the bed is out of use, from the list.")
    stamp = to_str(_now(clinic, now).replace(second=0, microsecond=0))
    db.execute("UPDATE beds SET active = ? WHERE id = ? AND clinic_id = ?", (active, bid, cid))
    if not active and bed["active"]:
        db.execute("INSERT INTO bed_closures(clinic_id, bed_id, reason, closed_at, closed_by) VALUES (?,?,?,?,?)", (cid, bid, reason, stamp, user_id))
    if active and not bed["active"]:
        db.execute("""UPDATE bed_closures SET reopened_at = CASE WHEN closed_at > ? THEN closed_at ELSE ? END, reopened_by = ?
                      WHERE clinic_id = ? AND bed_id = ? AND reopened_at IS NULL""", (stamp, stamp, user_id, cid, bid))
    audit.log(db, cid, user_id, "bed.active", "bed", bid, "on" if active else "off")


def closures(db, cid, bid=None):
    """0.206: the times beds were out of use, newest first (one bed's, or every bed's)."""
    sql = "SELECT * FROM bed_closures WHERE clinic_id = ?" + (" AND bed_id = ?" if bid is not None else "") + " ORDER BY closed_at DESC, id DESC"
    return [dict(r) for r in db.execute(sql, (cid, bid) if bid is not None else (cid,)).fetchall()]


# ------------------------------------------------------------------------------------------------------------------ the people in the beds
def _visit(db, clinic, vid):
    row = V.get(db, clinic["id"], vid)
    if not row:
        raise WardError("That visit was not found.")
    return row


def _open_stay(db, cid, vid):
    return db.execute("SELECT * FROM bed_stays WHERE clinic_id = ? AND visit_id = ? AND ended_at IS NULL", (cid, vid)).fetchone()


def _usable(db, clinic, bid):
    """A bed that exists here, is in use, is on a ward that is in use, and is empty."""
    bed = _bed(db, clinic, bid)
    ward = get_ward(db, clinic["id"], bed["ward_id"])
    if not bed["active"] or not ward or not ward["active"]:
        raise WardError("That bed is not in use.")
    if db.execute("SELECT 1 FROM bed_stays WHERE bed_id = ? AND ended_at IS NULL", (bid,)).fetchone():
        raise WardError("That bed is taken.")
    if bed["needs_cleaning"]:
        raise WardError("That bed is waiting to be cleaned.")                                            # 0.222
    return bed


def assign(db, clinic, user_id, visit_id, bed_id, now=None):
    """Put a person who is here into an empty bed. Returns the id of the bed stay."""
    cid, now = clinic["id"], _now(clinic, now)
    visit = _visit(db, clinic, visit_id)
    if visit["status"] != "in":
        raise WardError("Only a person who is here can be given a bed.")
    if visit["visit_type"] not in BED_TYPES:
        raise WardError("An outpatient visit does not use a bed.")
    if _open_stay(db, cid, visit_id):
        raise WardError("This person already has a bed. Use Move to change it.")
    _usable(db, clinic, bed_id)
    stamp = to_str(max(now, parse_dt(visit["arrived_at"])))
    sid = db.execute("INSERT INTO bed_stays(clinic_id, visit_id, bed_id, started_at, created_by) VALUES (?,?,?,?,?)",
                     (cid, visit_id, bed_id, stamp, user_id)).lastrowid
    audit.log(db, cid, user_id, "bed.assign", "visit", visit_id, visit["visit_type"])
    visitevents.notify(db, cid, visit_id, "visit.moved", stamp)                                          # 0.221: ADT A02 with no bed before
    return sid


def move(db, clinic, user_id, visit_id, bed_id, now=None):
    """Take a person out of the bed they are in and put them in another empty one, at the same minute."""
    cid, now = clinic["id"], _now(clinic, now)
    visit = _visit(db, clinic, visit_id)
    current = _open_stay(db, cid, visit_id)
    if not current:
        raise WardError("This person has no bed to move from.")
    if current["bed_id"] == bed_id:
        raise WardError("This person is in that bed already.")
    _usable(db, clinic, bed_id)
    stamp = to_str(now)
    if stamp < current["started_at"]:
        raise WardError("A move cannot be dated before the person went into their bed.")
    db.execute("UPDATE bed_stays SET ended_at = ? WHERE id = ? AND clinic_id = ?", (stamp, current["id"], cid))
    bedclean.freed(db, cid, [current["bed_id"]], stamp)                                                  # 0.222
    db.execute("INSERT INTO bed_stays(clinic_id, visit_id, bed_id, started_at, created_by) VALUES (?,?,?,?,?)", (cid, visit_id, bed_id, stamp, user_id))
    audit.log(db, cid, user_id, "bed.move", "visit", visit_id, visit["visit_type"])
    was = db.execute("SELECT w.name, b.label FROM beds b JOIN wards w ON w.id = b.ward_id WHERE b.id = ?", (current["bed_id"],)).fetchone()
    visitevents.notify(db, cid, visit_id, "visit.moved", stamp, prior=(was["name"], was["label"]))


def undo_last(db, clinic, user_id, visit_id, now=None):
    """Take back the last bed step of a person who is here: a bed just given (they have none again) or a move (they go back to the bed before).
    Only for an hour, only the latest step, and only while nothing built on it: the bed before must still be free and in use, and its stay must
    not have been charged. The mistaken stay is removed (the audit trail keeps that it happened); a cleaning that the move started for the bed
    before goes with it. Releasing a bed is not undone here. An HL7 address then hears A12 (cancel transfer)."""
    cid, now = clinic["id"], _now(clinic, now)
    visit = _visit(db, clinic, visit_id)
    if visit["status"] != "in":
        raise WardError("Only a person who is here can have a bed step taken back.")
    last = db.execute("SELECT * FROM bed_stays WHERE clinic_id = ? AND visit_id = ? ORDER BY started_at DESC, id DESC LIMIT 1", (cid, visit_id)).fetchone()
    if not last or last["ended_at"] is not None:
        raise WardError("There is nothing to take back. Only a bed just given, or a move, can be taken back, and not a release.")
    if now - parse_dt(last["started_at"]) > timedelta(minutes=UNDO_MINUTES):
        raise WardError("A bed step can only be taken back for an hour.")
    before = db.execute("SELECT * FROM bed_stays WHERE clinic_id = ? AND visit_id = ? AND id != ? ORDER BY started_at DESC, id DESC LIMIT 1",
                        (cid, visit_id, last["id"])).fetchone()
    back = before if before and before["ended_at"] == last["started_at"] else None                    # a move, not a bed given after a release
    cleaning = 0
    if back:
        if db.execute("SELECT 1 FROM bed_stay_charges WHERE clinic_id = ? AND bed_stay_id = ?", (cid, back["id"])).fetchone():
            raise WardError("The stay in the bed before has been charged, so it cannot be reopened.")
        bed = _bed(db, clinic, back["bed_id"])
        ward = get_ward(db, cid, bed["ward_id"])
        if not bed["active"] or not ward or not ward["active"]:
            raise WardError("The bed before is not in use.")
        if db.execute("SELECT 1 FROM bed_stays WHERE bed_id = ? AND id != ? AND (ended_at IS NULL OR started_at >= ?)",
                      (back["bed_id"], back["id"], back["ended_at"])).fetchone():
            raise WardError("The bed before is taken.")
        cleaning = db.execute("SELECT COUNT(*) FROM bed_cleanings WHERE bed_id = ? AND freed_at = ? AND cleaned_at IS NULL",
                              (back["bed_id"], back["ended_at"])).fetchone()[0]
        if bed["needs_cleaning"] and not cleaning:
            raise WardError("The bed before is waiting to be cleaned.")
    db.execute("DELETE FROM bed_stays WHERE id = ? AND clinic_id = ?", (last["id"], cid))
    if back:
        db.execute("UPDATE bed_stays SET ended_at = NULL WHERE id = ? AND clinic_id = ?", (back["id"], cid))
        if cleaning:
            db.execute("DELETE FROM bed_cleanings WHERE clinic_id = ? AND bed_id = ? AND freed_at = ? AND cleaned_at IS NULL", (cid, back["bed_id"], back["ended_at"]))
            db.execute("UPDATE beds SET needs_cleaning = 0 WHERE id = ? AND clinic_id = ?", (back["bed_id"], cid))
    audit.log(db, cid, user_id, "bed.undo", "visit", visit_id, "move" if back else "assign")
    visitevents.notify(db, cid, visit_id, "visit.move_cancelled", to_str(now))                       # 0.239: ADT A12 with the bed the person went back to


def release(db, clinic, user_id, visit_id, at=None, now=None):
    """The person leaves the bed. `at` is when, if that was earlier than now."""
    cid, now = clinic["id"], _now(clinic, now)
    visit = _visit(db, clinic, visit_id)
    current = _open_stay(db, cid, visit_id)
    if not current:
        raise WardError("This person has no bed to release.")
    if at:
        try:
            end = parse_dt(str(at).strip().replace("T", " ")[:16])
        except ValueError:
            raise WardError("Give the time they left the bed as 2026-12-31 14:30.")
    else:
        end = now
    if to_str(end) < current["started_at"]:
        raise WardError("A bed cannot be released before the person went into it.")
    if end > now:
        raise WardError("A bed cannot be released in the future.")
    db.execute("UPDATE bed_stays SET ended_at = ? WHERE id = ? AND clinic_id = ?", (to_str(end), current["id"], cid))
    bedclean.freed(db, cid, [current["bed_id"]], to_str(end))                                            # 0.222
    audit.log(db, cid, user_id, "bed.release", "visit", visit_id, visit["visit_type"])


def release_for_visit(db, cid, visit_id, ended_at):
    """Called when a visit finishes: the bed is let go at the minute the person left, and never before it was taken."""
    beds = bedclean.open_beds(db, cid, visit_id)
    db.execute("""UPDATE bed_stays SET ended_at = CASE WHEN started_at > ? THEN started_at ELSE ? END
                  WHERE clinic_id = ? AND visit_id = ? AND ended_at IS NULL""", (ended_at, ended_at, cid, visit_id))
    bedclean.freed(db, cid, beds, ended_at)


# ------------------------------------------------------------------------------------------------------------------------------ looking
def current(db, cid, visit_id):
    return db.execute("""SELECT s.*, b.label AS bed_label, w.name AS ward_name FROM bed_stays s JOIN beds b ON b.id = s.bed_id
                         JOIN wards w ON w.id = b.ward_id WHERE s.clinic_id = ? AND s.visit_id = ? AND s.ended_at IS NULL""", (cid, visit_id)).fetchone()


def history(db, cid, visit_id):
    return [dict(r) for r in db.execute("""SELECT s.*, b.label AS bed_label, w.name AS ward_name FROM bed_stays s JOIN beds b ON b.id = s.bed_id
                                           JOIN wards w ON w.id = b.ward_id WHERE s.clinic_id = ? AND s.visit_id = ?
                                           ORDER BY s.started_at, s.id""", (cid, visit_id)).fetchall()]


def board(db, clinic, now=None):
    """Every ward with its beds and who is in them, the beds that are free, and the inpatients who are here but have no bed yet."""
    cid, now = clinic["id"], _now(clinic, now)
    wards = [dict(r) for r in db.execute("SELECT * FROM wards WHERE clinic_id = ?", (cid,)).fetchall()]
    wards.sort(key=lambda w: (w["name"].lower(), w["id"]))
    by_id = {w["id"]: w for w in wards}
    for w in wards:
        w["beds"], w["total"], w["occupied"], w["free"], w["cleaning"] = [], 0, 0, 0, 0
    people = {r["bed_id"]: r for r in db.execute("""SELECT s.bed_id, s.started_at AS bed_since, v.id AS visit_id, v.patient_id, v.visit_type, v.arrived_at,
                                                    p.first_name, p.last_name FROM bed_stays s JOIN visits v ON v.id = s.visit_id
                                                    JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                                                    WHERE s.clinic_id = ? AND s.ended_at IS NULL""", (cid,)).fetchall()}
    free_beds = []
    for b in db.execute("SELECT * FROM beds WHERE clinic_id = ? ORDER BY id", (cid,)).fetchall():
        w = by_id.get(b["ward_id"])
        if not w:
            continue
        who = people.get(b["id"])
        occupant = None
        if who:
            occupant = {"visit_id": who["visit_id"], "patient_id": who["patient_id"], "name": f"{who['first_name']} {who['last_name']}",
                        "visit_type": who["visit_type"], "since": who["bed_since"], "days": V.days_so_far(who, now)}
        cleaning = bool(b["needs_cleaning"]) and not occupant
        w["beds"].append({"id": b["id"], "label": b["label"], "active": b["active"], "occupant": occupant, "cleaning": cleaning})
        if b["active"]:
            w["total"] += 1
            if occupant:
                w["occupied"] += 1
            elif cleaning:
                w["cleaning"] += 1                                                                        # 0.222: not free until cleaned
            else:
                w["free"] += 1
                if w["active"]:
                    free_beds.append({"id": b["id"], "label": b["label"], "ward_name": w["name"], "ward_id": w["id"]})
    free_beds.sort(key=lambda x: (x["ward_name"].lower(), x["id"]))
    waiting = []
    for r in db.execute("""SELECT v.id AS visit_id, v.patient_id, v.arrived_at, p.first_name, p.last_name FROM visits v
                           JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                           WHERE v.clinic_id = ? AND v.visit_type = 'inpatient' AND v.status = 'in'
                           AND NOT EXISTS (SELECT 1 FROM bed_stays s WHERE s.visit_id = v.id AND s.ended_at IS NULL)
                           ORDER BY v.arrived_at, v.id""", (cid,)).fetchall():
        waiting.append({"visit_id": r["visit_id"], "patient_id": r["patient_id"], "name": f"{r['first_name']} {r['last_name']}", "arrived_at": r["arrived_at"],
                        "waiting_min": max(0, int((now - parse_dt(r["arrived_at"])).total_seconds() // 60))})
    others = [{"visit_id": r["visit_id"], "patient_id": r["patient_id"], "name": f"{r['first_name']} {r['last_name']}", "visit_type": r["visit_type"],
               "arrived_at": r["arrived_at"]}
              for r in db.execute("""SELECT v.id AS visit_id, v.patient_id, v.visit_type, v.arrived_at, p.first_name, p.last_name FROM visits v
                                     JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                                     WHERE v.clinic_id = ? AND v.visit_type IN ('day_case','emergency') AND v.status = 'in'
                                     AND NOT EXISTS (SELECT 1 FROM bed_stays s WHERE s.visit_id = v.id AND s.ended_at IS NULL)
                                     ORDER BY v.arrived_at, v.id""", (cid,)).fetchall()]
    return {"wards": wards, "free_beds": free_beds, "waiting": waiting, "others": others, "cleaning_step": bedclean.is_on(db, cid)}
