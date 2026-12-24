"""Visit types (version 0.80). A visit is one coming of one person to the clinic, and it is one of four kinds:

  outpatient  seen and goes home (the ordinary clinic visit)
  day_case    admitted for a procedure and goes home the same day
  inpatient   admitted and stays, perhaps for days
  emergency   arrives unplanned and is sorted by how urgent it is (triage level 1 to 5)

A visit is planned, then the person is here ('in'), then it is finished. It can also be cancelled or missed before the person arrives.
Each kind has its own reasons for leaving, and the rules here keep the record honest: nobody is in two stays at once, an emergency
always has a triage level, a day case ends the day it began, and a visit never ends before it began or in the future.
The triage names are those of the Manchester Triage System: immediate, very urgent, urgent, standard, non-urgent.
Audit entries say what happened and never carry the words typed into a visit."""
from . import audit, bedclean, medrounds, nursing, patients as P, visitevents
from .timeutil import now_local, parse_dt, to_str

TYPES = {"outpatient": "Outpatient", "day_case": "Day case", "inpatient": "Inpatient", "emergency": "Emergency"}
TRIAGE = {1: "Immediate", 2: "Very urgent", 3: "Urgent", 4: "Standard", 5: "Non-urgent"}
DISPOSITIONS = {"home": "Went home", "referred": "Referred on", "transferred": "Transferred to another unit or hospital", "admitted": "Admitted as an inpatient",
                "left_against_advice": "Left against advice", "left_without_being_seen": "Left without being seen", "left_early": "Left before the visit was finished",
                "died": "Died"}
# What each kind of visit may end with. 'admitted' is never chosen by hand: admit_from_emergency() sets it, and makes the stay at the same moment.
ALLOWED = {"outpatient": ("home", "referred", "left_early"),
           "day_case": ("home", "transferred", "left_against_advice", "died"),
           "inpatient": ("home", "transferred", "left_against_advice", "died"),
           "emergency": ("home", "referred", "transferred", "left_against_advice", "left_without_being_seen", "died")}
STATUS_WORDS = {"planned": "Planned", "in": "Here now", "finished": "Finished", "cancelled": "Cancelled", "no_show": "Did not come"}
MAX_REASON, MAX_PLACE, MAX_NOTE = 200, 60, 500


class VisitError(Exception):
    pass


def _text(value, limit, what):
    value = (value or "").strip()
    if len(value) > limit:
        raise VisitError(f"Keep the {what} under {limit} characters.")
    return value


def _now(clinic, now):
    return now or now_local(clinic["timezone"])


def _kind(visit_type):
    if visit_type not in TYPES:
        raise VisitError("Pick one of the four kinds of visit.")
    return visit_type


def _patient(db, clinic, pid):
    p = P.get(db, clinic["id"], pid) if isinstance(pid, int) else None
    if not p:
        raise VisitError("That patient was not found.")
    if p["status"] == "archived":
        raise VisitError("This record is archived, so no visit can be added to it.")
    return p


def _provider(db, cid, provider_id):
    if not provider_id:
        return None
    if not db.execute("SELECT 1 FROM providers WHERE id = ? AND clinic_id = ?", (provider_id, cid)).fetchone():
        raise VisitError("That dentist was not found in this clinic.")
    return provider_id


def _appointment(db, cid, pid, appointment_id, own_visit=None):
    if not appointment_id:
        return None
    if not db.execute("SELECT 1 FROM appointments WHERE id = ? AND clinic_id = ? AND patient_id = ?", (appointment_id, cid, pid)).fetchone():
        raise VisitError("That diary booking does not belong to this patient.")
    taken = db.execute("""SELECT id FROM visits WHERE clinic_id = ? AND appointment_id = ? AND status NOT IN ('cancelled','no_show')
                          AND id != ?""", (cid, appointment_id, own_visit or 0)).fetchone()
    if taken:
        raise VisitError("That diary booking is already linked to a visit.")
    return appointment_id


def _triage(level):
    try:
        level = int(str(level).strip())
    except (TypeError, ValueError):
        raise VisitError("Give a triage level from 1 (immediate) to 5 (non-urgent).")
    if level not in TRIAGE:
        raise VisitError("Give a triage level from 1 (immediate) to 5 (non-urgent).")
    return level


def _one_open(db, cid, pid, kind, own_visit=None):
    if db.execute("SELECT 1 FROM visits WHERE clinic_id = ? AND patient_id = ? AND visit_type = ? AND status = 'in' AND id != ?",
                  (cid, pid, kind, own_visit or 0)).fetchone():
        raise VisitError(f"This patient already has a visit open as {TYPES[kind].lower()}. Finish it first.")


def get(db, cid, vid):
    return db.execute("SELECT * FROM visits WHERE id = ? AND clinic_id = ?", (vid, cid)).fetchone() if isinstance(vid, int) else None


def _load(db, clinic, vid):
    row = get(db, clinic["id"], vid)
    if not row:
        raise VisitError("That visit was not found.")
    return row


def plan(db, clinic, user_id, pid, visit_type, planned_for, reason="", location="", provider_id=None, appointment_id=None, now=None):
    """Book a visit ahead of time. An emergency cannot be planned: it is only ever registered when the person arrives."""
    cid, now = clinic["id"], _now(clinic, now)
    kind = _kind(visit_type)
    if kind == "emergency":
        raise VisitError("An emergency visit cannot be planned. Register it when the person arrives.")
    _patient(db, clinic, pid)
    try:
        when = parse_dt((planned_for or "").strip().replace("T", " ")[:16])
    except ValueError:
        raise VisitError("Give the day and time as 2026-12-31 14:30.")
    if when.date() < now.date():
        raise VisitError("A visit cannot be planned for a day that has already gone.")
    reason, location = _text(reason, MAX_REASON, "reason"), _text(location, MAX_PLACE, "place")
    provider_id = _provider(db, cid, provider_id)
    appointment_id = _appointment(db, cid, pid, appointment_id)
    vid = db.execute("""INSERT INTO visits(clinic_id, patient_id, visit_type, status, appointment_id, provider_id, reason, location, planned_for, created_by)
                        VALUES (?,?,?, 'planned', ?,?,?,?,?,?)""",
                     (cid, pid, kind, appointment_id, provider_id, reason, location, to_str(when), user_id)).lastrowid
    audit.log(db, cid, user_id, "visit.plan", "visit", vid, kind)
    return vid


def arrive(db, clinic, user_id, pid, visit_type, reason="", location="", provider_id=None, triage_level=None, visit_id=None, appointment_id=None, now=None):
    """The person is here. With visit_id, a planned visit begins; without, a walk-in is registered."""
    cid, now = clinic["id"], _now(clinic, now)
    kind = _kind(visit_type)
    _patient(db, clinic, pid)
    stamp = to_str(now)
    if kind == "emergency":
        level = _triage(triage_level)
    elif triage_level not in (None, ""):
        raise VisitError("A triage level belongs to emergency visits only.")
    else:
        level = None
    provider_id = _provider(db, cid, provider_id)
    if visit_id:
        row = _load(db, clinic, visit_id)
        if row["patient_id"] != pid:
            raise VisitError("That visit belongs to someone else.")
        if row["visit_type"] != kind:
            raise VisitError("That visit was planned as " + TYPES[row["visit_type"]].lower() + ".")
        if row["status"] != "planned":
            raise VisitError("Only a planned visit can begin. This one is " + STATUS_WORDS[row["status"]].lower() + ".")
        _one_open(db, cid, pid, kind)
        db.execute("""UPDATE visits SET status = 'in', arrived_at = ?, triage_level = ?, provider_id = COALESCE(?, provider_id),
                      location = CASE WHEN ? != '' THEN ? ELSE location END, reason = CASE WHEN ? != '' THEN ? ELSE reason END,
                      updated_at = datetime('now') WHERE id = ? AND clinic_id = ?""",
                   (stamp, level, provider_id, _text(location, MAX_PLACE, "place"), _text(location, MAX_PLACE, "place"),
                    _text(reason, MAX_REASON, "reason"), _text(reason, MAX_REASON, "reason"), visit_id, cid))
        vid = visit_id
    else:
        reason, location = _text(reason, MAX_REASON, "reason"), _text(location, MAX_PLACE, "place")
        appointment_id = _appointment(db, cid, pid, appointment_id)
        _one_open(db, cid, pid, kind)
        vid = db.execute("""INSERT INTO visits(clinic_id, patient_id, visit_type, status, appointment_id, provider_id, reason, location, triage_level,
                            arrived_at, created_by) VALUES (?,?,?, 'in', ?,?,?,?,?,?,?)""",
                         (cid, pid, kind, appointment_id, provider_id, reason, location, level, stamp, user_id)).lastrowid
    audit.log(db, cid, user_id, "visit.arrive", "visit", vid, kind)
    visitevents.notify(db, cid, vid, "visit.started", stamp)                                              # 0.221: other systems hear of it
    return vid


def finish(db, clinic, user_id, vid, disposition, at=None, note="", now=None):
    """The person leaves. `at` is when they left, if that was earlier than now."""
    cid, now = clinic["id"], _now(clinic, now)
    row = _load(db, clinic, vid)
    if row["status"] != "in":
        raise VisitError("Only a visit that is going on can be finished.")
    kind = row["visit_type"]
    if db.execute("SELECT 1 FROM theatre_cases WHERE clinic_id = ? AND visit_id = ? AND status IN ('in_theatre','operating','finished')", (cid, vid)).fetchone():
        raise VisitError("This person is in theatre. Finish or cancel the theatre case first.")      # 0.87
    if disposition == "admitted":
        raise VisitError("To admit someone from the emergency department, use Admit, which starts the stay at the same time.")
    if disposition not in ALLOWED[kind]:
        raise VisitError("Pick how the " + TYPES[kind].lower() + " visit ended, from the list.")
    if disposition == "left_without_being_seen" and db.execute("SELECT 1 FROM ed_episodes WHERE clinic_id = ? AND visit_id = ? AND seen_at IS NOT NULL",
                                                                (cid, vid)).fetchone():
        raise VisitError("A person who was seen by a clinician did not leave without being seen.")      # 0.86
    note = _text(note, MAX_NOTE, "note")
    if at:
        try:
            end = parse_dt(str(at).strip().replace("T", " ")[:16])
        except ValueError:
            raise VisitError("Give the time they left as 2026-12-31 14:30.")
    else:
        end = now
    began = parse_dt(row["arrived_at"])
    if end < began:
        raise VisitError("A visit cannot end before it began.")
    if end > now:
        raise VisitError("A visit cannot end in the future.")
    if kind == "day_case" and end.date() != began.date():
        raise VisitError("A day case goes home the day it began. If the person stays overnight, finish this and admit them as an inpatient.")
    db.execute("""UPDATE visits SET status = 'finished', ended_at = ?, disposition = ?, note = CASE WHEN ? != '' THEN ? ELSE note END,
                  updated_at = datetime('now') WHERE id = ? AND clinic_id = ?""", (to_str(end), disposition, note, note, vid, cid))
    beds = bedclean.open_beds(db, cid, vid)
    db.execute("""UPDATE bed_stays SET ended_at = CASE WHEN started_at > ? THEN started_at ELSE ? END
                  WHERE clinic_id = ? AND visit_id = ? AND ended_at IS NULL""", (to_str(end), to_str(end), cid, vid))   # 0.81: the bed is let go
    bedclean.freed(db, cid, beds, to_str(end))                                                             # 0.222
    nursing.end_visit(db, cid, vid, to_str(end))                                                           # 0.88: its care items end with it
    from . import transfers
    transfers.end_visit(db, cid, vid, to_str(end))                                                         # 0.223: a waiting transfer closes
    medrounds.end_visit(db, cid, vid, to_str(end))                                                         # 0.106: so do its medicine rounds
    audit.log(db, cid, user_id, "visit.finish", "visit", vid, f"{kind}, {disposition}")
    visitevents.notify(db, cid, vid, "visit.finished", to_str(end))


def admit_from_emergency(db, clinic, user_id, vid, location="", provider_id=None, reason=None, now=None):
    """Finish an emergency visit as 'admitted' and start the inpatient stay in the same step. Returns the new stay's id."""
    cid, now = clinic["id"], _now(clinic, now)
    row = _load(db, clinic, vid)
    if row["visit_type"] != "emergency" or row["status"] != "in":
        raise VisitError("Only an emergency visit that is going on can be admitted.")
    _one_open(db, cid, row["patient_id"], "inpatient")
    provider_id = _provider(db, cid, provider_id)
    location = _text(location, MAX_PLACE, "place")
    reason = _text(reason, MAX_REASON, "reason") if reason else row["reason"]
    stamp = to_str(max(now, parse_dt(row["arrived_at"])))
    db.execute("""UPDATE visits SET status = 'finished', ended_at = ?, disposition = 'admitted', updated_at = datetime('now')
                  WHERE id = ? AND clinic_id = ?""", (stamp, vid, cid))
    beds = bedclean.open_beds(db, cid, vid)
    db.execute("""UPDATE bed_stays SET ended_at = CASE WHEN started_at > ? THEN started_at ELSE ? END
                  WHERE clinic_id = ? AND visit_id = ? AND ended_at IS NULL""", (stamp, stamp, cid, vid))   # 0.81: the emergency bay is let go
    bedclean.freed(db, cid, beds, stamp)                                                                   # 0.222
    nursing.end_visit(db, cid, vid, stamp)                                                                 # 0.88: its care items end with it
    from . import transfers
    transfers.end_visit(db, cid, vid, stamp)                                                               # 0.223
    medrounds.end_visit(db, cid, vid, stamp)                                                               # 0.106: so do its medicine rounds
    stay = db.execute("""INSERT INTO visits(clinic_id, patient_id, visit_type, status, from_visit_id, provider_id, reason, location, arrived_at, created_by)
                         VALUES (?,?, 'inpatient', 'in', ?,?,?,?,?,?)""",
                      (cid, row["patient_id"], vid, provider_id or row["provider_id"], reason, location, stamp, user_id)).lastrowid
    audit.log(db, cid, user_id, "visit.admit", "visit", stay, "emergency to inpatient")
    visitevents.notify(db, cid, vid, "visit.finished", stamp)
    visitevents.notify(db, cid, stay, "visit.started", stamp)
    return stay


def _close_unarrived(db, clinic, user_id, vid, status, action, note, now):
    row = _load(db, clinic, vid)
    if row["status"] != "planned":
        raise VisitError("Only a planned visit can be " + ("cancelled." if status == "cancelled" else "marked as missed."))
    db.execute("UPDATE visits SET status = ?, note = CASE WHEN ? != '' THEN ? ELSE note END, updated_at = datetime('now') WHERE id = ? AND clinic_id = ?",
               (status, note, note, vid, clinic["id"]))
    audit.log(db, clinic["id"], user_id, action, "visit", vid, row["visit_type"])


def cancel(db, clinic, user_id, vid, reason, now=None):
    reason = _text(reason, MAX_NOTE, "reason")
    if not reason:
        raise VisitError("Say why the visit was cancelled.")
    _close_unarrived(db, clinic, user_id, vid, "cancelled", "visit.cancel", reason, now)


def no_show(db, clinic, user_id, vid, now=None):
    _close_unarrived(db, clinic, user_id, vid, "no_show", "visit.no_show", "", now)


def days_so_far(row, now):
    """Calendar days since the person was admitted: arriving on the 8th and looking on the 10th is 2."""
    return (now.date() - parse_dt(row["arrived_at"]).date()).days


_SELECT = """SELECT v.*, p.first_name, p.last_name, pr.name AS provider_name FROM visits v
             JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id LEFT JOIN providers pr ON pr.id = v.provider_id"""


def for_patient(db, cid, pid, limit=100):
    return db.execute(_SELECT + """ WHERE v.clinic_id = ? AND v.patient_id = ?
                                    ORDER BY COALESCE(v.arrived_at, v.planned_for, v.created_at) DESC, v.id DESC LIMIT ?""", (cid, pid, limit)).fetchall()


def board(db, clinic, now=None):
    """Who is here, and who is coming: the emergency waiting list (sickest first, then the longest wait), the stays so far, and the day's plans."""
    cid, now = clinic["id"], _now(clinic, now)
    today = now.date().isoformat()

    def here(kind, order):
        return [dict(r) for r in db.execute(_SELECT + " WHERE v.clinic_id = ? AND v.visit_type = ? AND v.status = 'in' ORDER BY " + order, (cid, kind)).fetchall()]

    emergency = here("emergency", "v.triage_level, v.arrived_at, v.id")
    for r in emergency:
        r["waiting_min"] = int((now - parse_dt(r["arrived_at"])).total_seconds() // 60)
    inpatients = here("inpatient", "v.arrived_at, v.id")
    for r in inpatients:
        r["days"] = days_so_far(r, now)
    planned = [dict(r) for r in db.execute(_SELECT + " WHERE v.clinic_id = ? AND v.status = 'planned' AND v.planned_for >= ? ORDER BY v.planned_for, v.id LIMIT 200",
                                           (cid, today)).fetchall()]
    return {"emergency": emergency, "inpatients": inpatients, "day_cases": here("day_case", "v.arrived_at, v.id"),
            "outpatients": here("outpatient", "v.arrived_at, v.id"),
            "today": [r for r in planned if r["planned_for"][:10] == today], "later": [r for r in planned if r["planned_for"][:10] > today]}
