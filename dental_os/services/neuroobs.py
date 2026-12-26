"""Neurological observations: the Glasgow Coma Scale and the pupils, for a person on a stay or in the emergency department (version 0.244).

The scale. The Glasgow Coma Scale's own site (glasgowcomascale.org, read 26 December 2026) lists the responses in rank order: eye opening
spontaneous, to sound, to pressure, none; verbal orientated, confused, words, sounds, none; motor obeys commands, localising, normal flexion,
abnormal flexion, extension, none. It writes the ratings in short as, for example, E2V4M6, adds them to a total from 3 to 15, and asks for the
full description to be kept with the numbers. The numbers for each response (eye 4 to 1, verbal 5 to 1, motor 6 to 1), and recording a
response that cannot be tested as NT with no total, are from the StatPearls chapter on the scale (NCBI Bookshelf NBK513298, read the same day).
The GCS-P, from the scale's own site, is the total less the number of pupils that do not react to light (0, 1 or 2), from 1 to 15.

Here a clinician records each set: the three responses, each a rating or not testable with a short reason, and each pupil's reaction (brisk,
sluggish, none, or not testable) and, if measured, its size in millimetres. A set with a response not testable has no total and no GCS-P; a set
with a pupil not testable has no GCS-P. Each set shows its change from the set before. No limit is set here for when a fall needs a doctor:
that is for the clinic's own policy. The reason written stays with the set, never in the activity log, and anonymising a person clears it."""
from . import audit, permissions, visits as V
from .timeutil import now_local, parse_dt, to_str

EYE = {4: "Spontaneous", 3: "To sound", 2: "To pressure", 1: "None"}
VERBAL = {5: "Orientated", 4: "Confused", 3: "Words", 2: "Sounds", 1: "None"}
MOTOR = {6: "Obeys commands", 5: "Localising", 4: "Normal flexion", 3: "Abnormal flexion", 2: "Extension", 1: "None"}
PUPIL = {"brisk": "Reacts briskly", "sluggish": "Reacts sluggishly", "none": "No reaction", "nt": "Not testable"}
VISIT_TYPES = ("inpatient", "day_case", "emergency")
MAX_REASON = 80
TIME_HELP = "Give the time as 2026-12-31 14:30."
SOURCES = "Glasgow Coma Scale: glasgowcomascale.org (Teasdale and Jennett, 1974; the structured approach of 2014). GCS-P: glasgowcomascale.org."


class NeuroError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _rating(value, scale, words):
    """A rating from the scale, or None for not testable (given as 'nt')."""
    if value == "nt":
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise NeuroError(words)
    if str(n) != str(value).strip() or n not in scale:
        raise NeuroError(words)
    return n


def _size(value):
    if value in (None, ""):
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise NeuroError("Give a pupil's size as a whole number of millimetres from 1 to 9, or leave it empty.")
    if str(n) != str(value).strip() or not 1 <= n <= 9:
        raise NeuroError("Give a pupil's size as a whole number of millimetres from 1 to 9, or leave it empty.")
    return n


def shorthand(eye, verbal, motor):
    """E4V5M6, with NT for a response not testable."""
    return "".join(f"{k}{'NT' if v is None else v}" for k, v in (("E", eye), ("V", verbal), ("M", motor)))


def record(db, clinic, user, visit_id, eye, verbal, motor, left, right, left_mm=None, right_mm=None, reason="", at=None, now=None):
    """Record one set of neurological observations."""
    cid = clinic["id"]
    now = (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)
    if not permissions.can_clinical(user):
        raise NeuroError("Only clinical staff can record neurological observations.")
    visit = V.get(db, cid, visit_id) if _id(visit_id) else None
    if not visit or visit["visit_type"] not in VISIT_TYPES or visit["status"] != "in":
        raise NeuroError("Pick a stay or an emergency visit that is going on.")
    e = _rating(eye, EYE, "Pick the eye opening, from the list.")
    v = _rating(verbal, VERBAL, "Pick the verbal response, from the list.")
    m = _rating(motor, MOTOR, "Pick the motor response, from the list.")
    for p in (left, right):
        if not isinstance(p, str) or p not in PUPIL:
            raise NeuroError("Pick each pupil's reaction to light, from the list.")
    lmm, rmm = _size(left_mm), _size(right_mm)
    if (left == "nt" and lmm) or (right == "nt" and rmm):
        raise NeuroError("A pupil that is not testable has no size.")
    reason = " ".join(reason.split()) if isinstance(reason, str) else ""
    untestable = None in (e, v, m) or "nt" in (left, right)
    if untestable and len(reason) < 3:
        raise NeuroError("Say why a response or a pupil could not be tested, for example a tube in the airway or a swollen eye.")
    if not untestable and reason:
        raise NeuroError("A reason is recorded only when something could not be tested.")
    if len(reason) > MAX_REASON:
        raise NeuroError("Keep the reason to 80 characters.")
    last = db.execute("SELECT MAX(taken_at) FROM neuro_obs WHERE clinic_id = ? AND visit_id = ?", (cid, visit["id"])).fetchone()[0]
    if at in (None, ""):
        when = now
    else:
        try:
            when = parse_dt(str(at).strip().replace("T", " ")[:16])
        except ValueError:
            raise NeuroError(TIME_HELP)
    if when > now:
        raise NeuroError("The time cannot be in the future.")
    if when < parse_dt(last or visit["arrived_at"]):
        raise NeuroError("The set cannot be before the visit began or the last set.")
    total = None if None in (e, v, m) else e + v + m
    gcs_p = None if total is None or "nt" in (left, right) else total - (left == "none") - (right == "none")
    oid = db.execute("""INSERT INTO neuro_obs(clinic_id, patient_id, visit_id, eye, verbal, motor, total, left_pupil, right_pupil, left_mm, right_mm,
                        gcs_p, reason, taken_at, taken_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, visit["patient_id"], visit["id"], e, v, m, total, left, right, lmm, rmm, gcs_p, reason, to_str(when), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "neuro.obs", "visit", visit["id"], shorthand(e, v, m))
    return oid


def for_visit(db, cid, visit_id):
    """Every set on a visit, oldest first, each with its shorthand and its change in total from the set before that had one."""
    out, before = [], None
    for r in db.execute("SELECT * FROM neuro_obs WHERE clinic_id = ? AND visit_id = ? ORDER BY taken_at, id", (cid, visit_id)):
        row = dict(r, short=shorthand(r["eye"], r["verbal"], r["motor"]))
        row["change"] = None if r["total"] is None or before is None else r["total"] - before
        if r["total"] is not None:
            before = r["total"]
        out.append(row)
    return out


def board(db, clinic):
    """Everyone on a stay or in the emergency department now, with their latest set and its change: the lowest totals first, then sets
    with no total, then people with no set yet."""
    cid = clinic["id"]
    rows = db.execute("""SELECT v.id AS visit_id, v.visit_type, v.arrived_at, p.first_name, p.last_name, v.patient_id FROM visits v
                         JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                         WHERE v.clinic_id = ? AND v.status = 'in' AND v.visit_type IN ('inpatient','day_case','emergency')
                         ORDER BY v.arrived_at, v.id""", (cid,)).fetchall()
    out = []
    for r in rows:
        sets = for_visit(db, cid, r["visit_id"])
        out.append(dict(r, last=sets[-1] if sets else None))
    rank = lambda x: (2, 0, "") if not x["last"] else (1, 0, x["last"]["taken_at"]) if x["last"]["total"] is None else (0, x["last"]["total"], x["last"]["taken_at"])  # noqa: E731
    out.sort(key=rank)
    return out
