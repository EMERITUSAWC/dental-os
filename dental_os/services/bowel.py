"""Bowel charts (version 0.247): each bowel movement of a person on a stay or in the emergency department, with its Bristol stool type.

The Bristol stool types are given in the words of Hertfordshire Partnership University NHS Foundation Trust's Bristol Stool Chart page (read
26 December 2026): type 1 separate hard lumps, like nuts (hard to pass); 2 sausage-shaped but lumpy; 3 like a sausage but with cracks on its
surface; 4 like a sausage or snake, smooth and soft; 5 soft blobs with clear cut edges (passed easily); 6 fluffy pieces with ragged edges, a
mushy stool; 7 watery, no solid pieces, entirely liquid. The same page says types 1 and 2 show constipation and types 3 to 5 are ideal, and
that type 7 can also come with constipation (overflow). What a bowel chart records here (time, type, amount, colour, and whether a sample was
sent) follows Wirral Community Health and Care NHS Foundation Trust's infection prevention stool chart (November 2022, read the same day).

No limit is set here for how many days without a bowel movement, or how many loose stools, need action: that is for the clinic's own policy.
Typed words stay with the record, never in the activity log; anonymising a person clears them."""
from . import audit, permissions, visits as V
from .timeutil import now_local, parse_dt, to_str

TYPES = {1: "Separate hard lumps, like nuts (hard to pass)", 2: "Sausage-shaped but lumpy", 3: "Like a sausage but with cracks on its surface",
         4: "Like a sausage or snake, smooth and soft", 5: "Soft blobs with clear cut edges (passed easily)",
         6: "Fluffy pieces with ragged edges, a mushy stool", 7: "Watery, no solid pieces. Entirely liquid"}
BANDS = {"constipation": "In the constipation range (types 1 and 2)", "ideal": "In the ideal range (types 3 to 5)"}
AMOUNTS = {"small": "Small", "medium": "Medium", "large": "Large"}
VISIT_TYPES = ("inpatient", "day_case", "emergency")
MAX_COLOUR, MAX_NOTE = 30, 120
TIME_HELP = "Give the time as 2026-12-31 14:30."
SOURCES = ("Bristol stool types and ranges: Hertfordshire Partnership University NHS Foundation Trust, Bristol Stool Chart. What is recorded: "
           "Wirral Community Health and Care NHS Foundation Trust, infection prevention stool chart, November 2022.")


class BowelError(Exception):
    pass


def band(stool_type):
    return "constipation" if stool_type in (1, 2) else "ideal" if stool_type in (3, 4, 5) else None


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _clean(value, limit, long):
    text = " ".join(value.split()) if isinstance(value, str) else ""
    if len(text) > limit:
        raise BowelError(long)
    return text


def record(db, clinic, user, visit_id, stool_type, amount, colour="", sample_sent=False, note="", at=None, now=None):
    cid = clinic["id"]
    now = (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)
    if not permissions.can_clinical(user):
        raise BowelError("Only clinical staff can fill in the bowel chart.")
    visit = V.get(db, cid, visit_id) if _id(visit_id) else None
    if not visit or visit["visit_type"] not in VISIT_TYPES or visit["status"] != "in":
        raise BowelError("Pick a stay or an emergency visit that is going on.")
    try:
        t = int(stool_type)
    except (TypeError, ValueError):
        raise BowelError("Pick the Bristol stool type, from 1 to 7.")
    if str(t) != str(stool_type).strip() or t not in TYPES:
        raise BowelError("Pick the Bristol stool type, from 1 to 7.")
    if not isinstance(amount, str) or amount not in AMOUNTS:
        raise BowelError("Pick the amount, from the list.")
    colour = _clean(colour, MAX_COLOUR, f"Keep the colour to {MAX_COLOUR} characters.")
    note = _clean(note, MAX_NOTE, f"Keep the note to {MAX_NOTE} characters.")
    if sample_sent not in (True, False):
        raise BowelError("Say whether a sample was sent.")
    if at in (None, ""):
        when = now
    else:
        try:
            when = parse_dt(str(at).strip().replace("T", " ")[:16])
        except ValueError:
            raise BowelError(TIME_HELP)
    if when > now:
        raise BowelError("The time cannot be in the future.")
    if when < parse_dt(visit["arrived_at"]):
        raise BowelError("The time cannot be before the visit began.")
    bid = db.execute("""INSERT INTO bowel_movements(clinic_id, patient_id, visit_id, passed_at, stool_type, amount, colour, sample_sent, note, recorded_by)
                        VALUES (?,?,?,?,?,?,?,?,?,?)""",
                     (cid, visit["patient_id"], visit["id"], to_str(when), t, amount, colour, 1 if sample_sent else 0, note, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "bowel.record", "visit", visit["id"], f"type {t}, {amount}" + (", sample sent" if sample_sent else ""))
    return bid


def for_visit(db, cid, visit_id):
    return [dict(r, band=band(r["stool_type"])) for r in
            db.execute("SELECT * FROM bowel_movements WHERE clinic_id = ? AND visit_id = ? ORDER BY passed_at, id", (cid, visit_id))]


def board(db, clinic, now=None):
    """Everyone on a stay or in the emergency department now, with their last bowel movement and the hours since it (or since they
    arrived, when none is recorded): the longest first."""
    cid = clinic["id"]
    now = (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)
    out = []
    for r in db.execute("""SELECT v.id AS visit_id, v.patient_id, v.arrived_at, p.first_name, p.last_name,
                                  (SELECT MAX(b.passed_at) FROM bowel_movements b WHERE b.clinic_id = v.clinic_id AND b.visit_id = v.id) AS last_at
                           FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                           WHERE v.clinic_id = ? AND v.status = 'in' AND v.visit_type IN ('inpatient','day_case','emergency')""", (cid,)):
        since = parse_dt(r["last_at"] or r["arrived_at"])
        last = db.execute("SELECT * FROM bowel_movements WHERE clinic_id = ? AND visit_id = ? ORDER BY passed_at DESC, id DESC LIMIT 1",
                          (cid, r["visit_id"])).fetchone()
        out.append(dict(r, last=dict(last, band=band(last["stool_type"])) if last else None,
                        hours=max(0, int((now - since).total_seconds() // 3600))))
    out.sort(key=lambda x: (-x["hours"], x["visit_id"]))
    return out
