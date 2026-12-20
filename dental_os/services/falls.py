"""Falls in hospital: the falls assessment for inpatients at risk, and what happens after an inpatient falls (version 0.165).

NICE guideline NG249 (falls: assessment and prevention in older people and in people 50 and over at higher risk, 2025) asks hospitals to offer a
comprehensive falls assessment to inpatients aged 65 or over, and to inpatients aged 50 to 64 who have a condition that raises their risk. The
Royal College of Physicians' National Audit of Inpatient Falls checks six parts of that assessment: vision, lying and standing blood pressure, a
delirium screen (4AT), a medicines review, walking and transfers, and continence. An assessment with five or more of the six is counted as a good
one. It is repeated weekly, and sooner after a fall or a change in the person's condition.
NICE quality standard QS86 (statements 4 to 6, 2015) asks that anyone who falls during a hospital stay is checked for signs of a fracture or a
spinal injury before being moved, is moved with safe manual handling when there are such signs, and has a medical examination. Its post-fall
protocol puts that examination within 12 hours, or within 30 minutes when fast-tracked: signs of serious injury, a person highly vulnerable to
injury, or a person who could not be moved.

Here, on an inpatient stay or day case, a clinician records each falls assessment (which of the six parts were done, and for a person aged 50 to
64 the condition that raises their risk) and each fall (when, whether the check was made before moving, any signs of fracture or spinal injury
and then whether the person was moved safely, a head injury, and whether the fall is fast-tracked: signs of injury or a head injury always are).
A dentist or a manager records the medical examination with the harm the fall caused. The board shows, for stays going on, people 65 or over not
yet assessed, assessments due again (over 7 days old, or older than a fall), and falls waiting for their medical examination with the time it
is due. The report gives, for a range of days, the stays of people 65 or over, the share assessed and the share with a good assessment, and the
falls: how many, with signs of injury, with a head injury, checked before moving, examined in time, and by harm. Falls per 1,000 bed days is not
worked out yet. The condition written stays with the assessment, never in the activity log."""
from datetime import timedelta

from . import audit, permissions, visits as V
from .timeutil import now_local, parse_date, parse_dt, to_str

PARTS = {"vision": "Vision", "blood_pressure": "Lying and standing blood pressure", "delirium": "Delirium screen (4AT)",
         "medicines": "Medicines review", "mobility": "Walking and transfers", "continence": "Continence"}
GOOD = 5
HARMS = {"none": "No harm", "low": "Low harm", "moderate": "Moderate harm", "severe": "Severe harm", "death": "Death"}
STAY_TYPES = ("inpatient", "day_case")
AGE_ALWAYS, AGE_WITH_REASON = 65, 50
REVIEW_DAYS = 7
EXAM_MINUTES = {True: 30, False: 12 * 60}
MAX_REASON = 80
TIME_HELP = "Give the time as 2026-12-31 14:30."


class FallsError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _clinical(user):
    if not permissions.can_clinical(user):
        raise FallsError("Only clinical staff can record falls care.")


def _time(at, now, floor, too_early):
    if at in (None, ""):
        when = now
    else:
        try:
            when = parse_dt(str(at).strip().replace("T", " ")[:16])
        except ValueError:
            raise FallsError(TIME_HELP)
    if when > now:
        raise FallsError("The time cannot be in the future.")
    if when < parse_dt(floor):
        raise FallsError(too_early)
    return when


def _age(dob, on):
    born = parse_date(dob)
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def _stay(db, clinic, visit_id):
    visit = V.get(db, clinic["id"], visit_id) if _id(visit_id) else None
    if not visit or visit["visit_type"] not in STAY_TYPES or visit["status"] != "in":
        raise FallsError("Pick an inpatient stay or day case that is going on.")
    person = db.execute("SELECT dob FROM patients WHERE id = ? AND clinic_id = ?", (visit["patient_id"], clinic["id"])).fetchone()
    return visit, person


def _flag(value, words):
    if not isinstance(value, bool):
        raise FallsError(words)
    return 1 if value else 0


def assess(db, clinic, user, visit_id, done, reason="", at=None, now=None):
    """Record a falls assessment: done is the parts carried out. A person aged 50 to 64 needs the condition that raises their risk."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    visit, person = _stay(db, clinic, visit_id)
    if not person or not person["dob"]:
        raise FallsError("Add the date of birth first: the assessment depends on age.")
    if not isinstance(done, (list, tuple, set)) or any(not isinstance(p, str) or p not in PARTS for p in done):
        raise FallsError("Pick the parts of the assessment from the list.")
    if not done:
        raise FallsError("Tick at least one part of the assessment that was done.")
    reason = " ".join(reason.split()) if isinstance(reason, str) else ""
    if len(reason) > MAX_REASON:
        raise FallsError("Keep the condition to 80 characters.")
    last = db.execute("SELECT MAX(assessed_at) FROM falls_assessments WHERE clinic_id = ? AND visit_id = ?", (cid, visit["id"])).fetchone()[0]
    when = _time(at, now, last or visit["arrived_at"], "The assessment cannot be before the stay began or the last assessment.")
    age = _age(person["dob"], when.date())
    if age < AGE_WITH_REASON:
        raise FallsError("The falls assessment is for people aged 50 or over.")
    if age < AGE_ALWAYS and len(reason) < 3:
        raise FallsError("For a person aged 50 to 64, say the condition that raises their risk of falling.")
    if age >= AGE_ALWAYS:
        reason = ""
    marks = [1 if p in done else 0 for p in PARTS]
    aid = db.execute(f"""INSERT INTO falls_assessments(clinic_id, patient_id, visit_id, kind, {", ".join(PARTS)}, reason, assessed_at, assessed_by)
                         VALUES (?,?,?,?,{",".join("?" * len(PARTS))},?,?,?)""",
                     (cid, visit["patient_id"], visit["id"], "review" if last else "admission", *marks, reason, to_str(when), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "falls.assess", "visit", visit["id"], str(sum(marks)))
    return aid


def record_fall(db, clinic, user, visit_id, checked_first, injury_signs, moved_safely, head_injury, vulnerable=False, at=None, now=None):
    """Record a fall during the stay. moved_safely is asked only when there are signs of a fracture or a spinal injury."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    visit, _ = _stay(db, clinic, visit_id)
    checked = _flag(checked_first, "Say whether the person was checked for injury before being moved.")
    signs = _flag(injury_signs, "Say whether there were signs of a fracture or a spinal injury.")
    head = _flag(head_injury, "Say whether there was a head injury.")
    if signs:
        moved = _flag(moved_safely, "Say whether the person was moved with safe manual handling.")
    elif moved_safely is not None:
        raise FallsError("Safe manual handling is recorded only when there were signs of injury.")
    else:
        moved = None
    fast = 1 if signs or head or vulnerable is True else 0
    when = _time(at, now, visit["arrived_at"], "The fall cannot be before the stay began.")
    if db.execute("SELECT 1 FROM inpatient_falls WHERE clinic_id = ? AND visit_id = ? AND fell_at = ?", (cid, visit["id"], to_str(when))).fetchone():
        raise FallsError("A fall is already recorded at that minute.")
    fid = db.execute("""INSERT INTO inpatient_falls(clinic_id, patient_id, visit_id, fell_at, recorded_by, checked_first, injury_signs, moved_safely,
                        head_injury, fast_track) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                     (cid, visit["patient_id"], visit["id"], to_str(when), user["id"], checked, signs, moved, head, fast)).lastrowid
    audit.log(db, cid, user["id"], "falls.fall", "visit", visit["id"], "fast_track" if fast else "")
    return fid


def examine(db, clinic, user, fall_id, harm, at=None, now=None):
    """A dentist or a manager records the medical examination after the fall, and the harm the fall caused."""
    cid, now = clinic["id"], _now(clinic, now)
    if not permissions.can_sign(user):
        raise FallsError("Only a dentist or a manager can record the medical examination.")
    row = db.execute("SELECT * FROM inpatient_falls WHERE id = ? AND clinic_id = ?", (fall_id, cid)).fetchone() if _id(fall_id) else None
    if not row:
        raise FallsError("That fall was not found.")
    if row["examined_at"]:
        raise FallsError("The medical examination is already recorded.")
    if not isinstance(harm, str) or harm not in HARMS:
        raise FallsError("Pick the harm the fall caused, from the list.")
    when = _time(at, now, row["fell_at"], "The examination cannot be before the fall.")
    db.execute("UPDATE inpatient_falls SET examined_at = ?, examined_by = ?, harm = ? WHERE id = ? AND clinic_id = ?",
               (to_str(when), user["id"], harm, row["id"], cid))
    audit.log(db, cid, user["id"], "falls.examine", "visit", row["visit_id"], harm)


def exam_due(fall):
    return parse_dt(fall["fell_at"]) + timedelta(minutes=EXAM_MINUTES[bool(fall["fast_track"])])


def _in_time(fall):
    return bool(fall["examined_at"]) and parse_dt(fall["examined_at"]) <= exam_due(fall)


def _good(a):
    return sum(a[p] for p in PARTS) >= GOOD


def board(db, clinic, now=None):
    """Stays going on: people 65 or over not assessed, assessments due again, and falls waiting for the medical examination."""
    cid, now = clinic["id"], _now(clinic, now)
    rows = db.execute("""SELECT v.*, p.first_name, p.last_name, p.dob FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                         WHERE v.clinic_id = ? AND v.status = 'in' AND v.visit_type IN ('inpatient','day_case') ORDER BY v.arrived_at, v.id""",
                      (cid,)).fetchall()
    out = {"unassessed": [], "review_due": [], "exam_due": []}
    for v in rows:
        last = db.execute("SELECT MAX(assessed_at) FROM falls_assessments WHERE clinic_id = ? AND visit_id = ?", (cid, v["id"])).fetchone()[0]
        fell = db.execute("SELECT MAX(fell_at) FROM inpatient_falls WHERE clinic_id = ? AND visit_id = ?", (cid, v["id"])).fetchone()[0]
        if not last:
            if v["dob"] and _age(v["dob"], now.date()) >= AGE_ALWAYS:
                out["unassessed"].append(dict(v))
        elif parse_dt(last) + timedelta(days=REVIEW_DAYS) < now or (fell and fell > last):
            out["review_due"].append(dict(v, last=last, after_fall=bool(fell and fell > last)))
    for f in db.execute("""SELECT f.*, p.first_name, p.last_name FROM inpatient_falls f JOIN patients p ON p.id = f.patient_id AND p.clinic_id = f.clinic_id
                           WHERE f.clinic_id = ? AND f.examined_at IS NULL ORDER BY f.fell_at, f.id""", (cid,)).fetchall():
        due = exam_due(f)
        out["exam_due"].append(dict(f, due=to_str(due), overdue=due < now))
    return out


def for_visit(db, cid, visit_id):
    """The stay's assessments and falls, and its latest 4AT delirium screen (0.167), with whether it is newer than the latest assessment: the
    assessment form then offers the delirium part already ticked (0.171)."""
    assessments = db.execute("SELECT * FROM falls_assessments WHERE clinic_id = ? AND visit_id = ? ORDER BY assessed_at, id", (cid, visit_id)).fetchall()
    screen = db.execute("SELECT id, total, band, screened_at FROM delirium_screens WHERE clinic_id = ? AND visit_id = ? ORDER BY screened_at DESC, id DESC LIMIT 1",
                        (cid, visit_id)).fetchone()
    newer = bool(screen) and (not assessments or screen["screened_at"] > assessments[-1]["assessed_at"])
    return {"assessments": assessments,
            "falls": [dict(f, due=to_str(exam_due(f))) for f in
                      db.execute("SELECT * FROM inpatient_falls WHERE clinic_id = ? AND visit_id = ? ORDER BY fell_at, id", (cid, visit_id))],
            "delirium": dict(screen, newer=newer) if screen else None}


def _share(part, whole):
    return round(100 * part / whole) if whole else None


def report(db, clinic, start, end):
    """Between two dates (at most a year apart): stays started for people 65 or over, the share assessed and with a good assessment; and the falls
    in the range, with signs of injury, with a head injury, checked before moving, examined in time, and by harm."""
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise FallsError("Give both dates as 2026-12-31.")
    if last < first:
        raise FallsError("The end date must not be before the start date.")
    if (last - first).days > 366:
        raise FallsError("Pick a range of one year or less.")
    cid, span = clinic["id"], (first.isoformat(), last.isoformat())
    stays = db.execute("""SELECT v.id, v.arrived_at, p.dob FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                          WHERE v.clinic_id = ? AND v.visit_type IN ('inpatient','day_case') AND v.arrived_at IS NOT NULL
                            AND substr(v.arrived_at, 1, 10) BETWEEN ? AND ?""", (cid, *span)).fetchall()
    counted = assessed = good = 0
    for v in stays:
        if not v["dob"] or _age(v["dob"], parse_dt(v["arrived_at"]).date()) < AGE_ALWAYS:
            continue
        counted += 1
        rows = db.execute("SELECT * FROM falls_assessments WHERE clinic_id = ? AND visit_id = ?", (cid, v["id"])).fetchall()
        assessed += bool(rows)
        good += any(_good(a) for a in rows)
    falls = db.execute("SELECT * FROM inpatient_falls WHERE clinic_id = ? AND substr(fell_at, 1, 10) BETWEEN ? AND ?", (cid, *span)).fetchall()
    return {"stays": counted, "assessed": _share(assessed, counted), "good": _share(good, counted), "falls": len(falls),
            "injury_signs": sum(f["injury_signs"] for f in falls), "head_injury": sum(f["head_injury"] for f in falls),
            "checked_first": _share(sum(f["checked_first"] for f in falls), len(falls)),
            "examined_in_time": _share(sum(_in_time(f) for f in falls), len(falls)),
            "harm": {k: sum(1 for f in falls if f["harm"] == k) for k in HARMS}, "not_examined": sum(1 for f in falls if not f["examined_at"])}
