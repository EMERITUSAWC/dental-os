"""Wound charts (version 0.246): each wound a person has, and a review of it at each dressing change, until it heals.

What is recorded follows the TIME approach to wound assessment as an NHS tissue viability service sets it out (Oxford Health NHS Foundation
Trust, Tissue viability: wounds, read 26 December 2026): the tissue in the wound bed, signs of infection or inflammation, the moisture (how
much the wound weeps), the edges, and the surrounding skin; with the wound's surface area and depth reviewed over time. The tissue types
(epithelial, granulation, slough, necrotic, bone or tendon, and over-granulation), the amounts of exudate (nil, low, moderate, high) and the
signs of infection (heat, redness, more pain, more exudate) are the words of Gloucestershire Hospitals NHS Foundation Trust's Wound Care
Dressing Guide 2025 (read the same day). Pressure ulcers stay on the pressure ulcer page, which has its own categories.

Here a clinician opens a wound with its site and kind, then reviews it: length, width and depth in millimetres, the tissue seen, the exudate,
any signs of infection, a short note on the edges and surrounding skin, the dressing put on and when the next change is due. Each review shows
the area (length by width) and its change from the first review. No healing target or alert is set here: that is for the clinic's own policy.
A wound is closed as healed. Typed words stay with the record, never in the activity log; anonymising a person clears them."""
from . import audit, permissions
from .timeutil import now_local, parse_dt, to_str

KINDS = {"surgical": "Surgical wound", "burn": "Burn", "leg_ulcer": "Leg ulcer", "diabetic_foot": "Diabetic foot ulcer",
         "trauma": "Cut, tear or graze", "other": "Other wound"}
TISSUE = {"epithelial": "Epithelial", "granulation": "Granulation", "slough": "Slough", "necrotic": "Necrotic", "bone_tendon": "Bone or tendon",
          "overgranulation": "Over-granulation"}
EXUDATE = {"nil": "Nil", "low": "Low", "moderate": "Moderate", "high": "High"}
INFECTION = {"heat": "Heat", "redness": "Redness", "pain": "More pain", "exudate": "More exudate"}
MAX_SITE, MAX_NOTE, MAX_DRESSING = 60, 160, 80
MAX_MM = 999
TIME_HELP = "Give the time as 2026-12-31 14:30."
SOURCES = ("TIME wound assessment: Oxford Health NHS Foundation Trust, Tissue viability: wounds. Tissue types, exudate and signs of infection: "
           "Gloucestershire Hospitals NHS Foundation Trust, Wound Care Dressing Guide 2025.")


class WoundError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _clean(value, limit, long):
    text = " ".join(value.split()) if isinstance(value, str) else ""
    if len(text) > limit:
        raise WoundError(long)
    return text


def _when(at, now, words=TIME_HELP):
    if at in (None, ""):
        return now
    try:
        return parse_dt(str(at).strip().replace("T", " ")[:16])
    except ValueError:
        raise WoundError(words)


def _mm(value, required, what):
    if value in (None, ""):
        if required:
            raise WoundError(f"Give the {what} in whole millimetres.")
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise WoundError(f"Give the {what} in whole millimetres, from 0 to {MAX_MM}.")
    if str(n) != str(value).strip() or not 0 <= n <= MAX_MM:
        raise WoundError(f"Give the {what} in whole millimetres, from 0 to {MAX_MM}.")
    return n


def _codes(values, table, words):
    values = list(values or [])
    if any(not isinstance(v, str) or v not in table for v in values) or len(set(values)) != len(values):
        raise WoundError(words)
    return ",".join(k for k in table if k in values)          # kept in the list's own order


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _clinical(user):
    if not permissions.can_clinical(user):
        raise WoundError("Only clinical staff can record wounds.")


def get(db, cid, wound_id):
    return db.execute("SELECT * FROM wounds WHERE id = ? AND clinic_id = ?", (wound_id, cid)).fetchone() if _id(wound_id) else None


def open_wound(db, clinic, user, pid, site, kind, at=None, now=None):
    cid = clinic["id"]
    _clinical(user)
    now = _now(clinic, now)
    person = db.execute("SELECT id FROM patients WHERE id = ? AND clinic_id = ? AND status = 'active'", (pid, cid)).fetchone() if _id(pid) else None
    if not person:
        raise WoundError("Pick a person of this clinic.")
    site = _clean(site, MAX_SITE, f"Keep the site to {MAX_SITE} characters.")
    if len(site) < 3:
        raise WoundError("Say where the wound is, for example left heel or abdomen, midline.")
    if not isinstance(kind, str) or kind not in KINDS:
        raise WoundError("Pick the kind of wound, from the list.")
    when = _when(at, now)
    if when > now:
        raise WoundError("The time cannot be in the future.")
    wid = db.execute("INSERT INTO wounds(clinic_id, patient_id, site, kind, found_at, opened_by) VALUES (?,?,?,?,?,?)",
                     (cid, pid, site, kind, to_str(when), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "wound.open", "wound", wid, kind)
    return wid


def review(db, clinic, user, wound_id, length, width, depth=None, tissue=(), exudate="", infection=(), note="", dressing="", next_due=None,
           at=None, now=None):
    cid = clinic["id"]
    _clinical(user)
    now = _now(clinic, now)
    w = get(db, cid, wound_id)
    if not w:
        raise WoundError("Pick a wound of this clinic.")
    if w["healed_at"]:
        raise WoundError("This wound is closed as healed. Open a new wound if it has broken down again.")
    ln, wd = _mm(length, True, "length"), _mm(width, True, "width")
    dp = _mm(depth, False, "depth")
    tissue = _codes(tissue, TISSUE, "Pick the tissue seen from the list.")
    if not tissue:
        raise WoundError("Pick at least one kind of tissue seen in the wound.")
    if not isinstance(exudate, str) or exudate not in EXUDATE:
        raise WoundError("Pick how much the wound weeps (exudate), from the list.")
    infection = _codes(infection, INFECTION, "Pick the signs of infection from the list.")
    note = _clean(note, MAX_NOTE, f"Keep the note on the edges and skin to {MAX_NOTE} characters.")
    dressing = _clean(dressing, MAX_DRESSING, f"Keep the dressing to {MAX_DRESSING} characters.")
    when = _when(at, now)
    if when > now:
        raise WoundError("The time cannot be in the future.")
    last = db.execute("SELECT MAX(seen_at) FROM wound_reviews WHERE clinic_id = ? AND wound_id = ?", (cid, w["id"])).fetchone()[0]
    if when < parse_dt(last or w["found_at"]):
        raise WoundError("The review cannot be before the wound was found or the last review.")
    due = None
    if next_due not in (None, ""):
        due = _when(next_due, now, "Give the next change as 2026-12-31 14:30, or leave it empty.")
        if due <= when:
            raise WoundError("The next change must be after this review.")
    rid = db.execute("""INSERT INTO wound_reviews(clinic_id, patient_id, wound_id, seen_at, length_mm, width_mm, depth_mm, tissue, exudate,
                        infection, note, dressing, next_due, seen_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, w["patient_id"], w["id"], to_str(when), ln, wd, dp, tissue, exudate, infection, note, dressing,
                      to_str(due) if due else None, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "wound.review", "wound", w["id"], f"{ln}x{wd} mm, exudate {exudate}")
    return rid


def heal(db, clinic, user, wound_id, at=None, now=None):
    cid = clinic["id"]
    _clinical(user)
    now = _now(clinic, now)
    w = get(db, cid, wound_id)
    if not w:
        raise WoundError("Pick a wound of this clinic.")
    if w["healed_at"]:
        raise WoundError("This wound is already closed as healed.")
    when = _when(at, now)
    last = db.execute("SELECT MAX(seen_at) FROM wound_reviews WHERE clinic_id = ? AND wound_id = ?", (cid, w["id"])).fetchone()[0]
    if when > now:
        raise WoundError("The time cannot be in the future.")
    if when < parse_dt(last or w["found_at"]):
        raise WoundError("A wound cannot heal before it was found or before its last review.")
    db.execute("UPDATE wounds SET healed_at = ?, healed_by = ? WHERE id = ? AND clinic_id = ?", (to_str(when), user["id"], w["id"], cid))
    audit.log(db, cid, user["id"], "wound.healed", "wound", w["id"])


def reviews(db, cid, wound_id):
    """A wound's reviews, oldest first, each with its area in square millimetres and the change in area, in per cent, from the first review."""
    out, first = [], None
    for r in db.execute("SELECT * FROM wound_reviews WHERE clinic_id = ? AND wound_id = ? ORDER BY seen_at, id", (cid, wound_id)):
        area = r["length_mm"] * r["width_mm"]
        if first is None:
            first = area
        change = None if not out or not first else round((area - first) * 100 / first)
        out.append(dict(r, area=area, change=change, tissue_list=[t for t in r["tissue"].split(",") if t],
                        infection_list=[t for t in (r["infection"] or "").split(",") if t]))
    return out


def for_patient(db, cid, pid):
    out = []
    for w in db.execute("SELECT * FROM wounds WHERE clinic_id = ? AND patient_id = ? ORDER BY healed_at IS NOT NULL, found_at DESC, id DESC", (cid, pid)):
        out.append(dict(w, reviews=reviews(db, cid, w["id"])))
    return out


def board(db, clinic, now=None):
    """Every wound not yet healed, with its last review: those whose next change is overdue first, then by when the change is due, then
    wounds with no review yet."""
    cid = clinic["id"]
    now = to_str(_now(clinic, now))
    out = []
    for w in db.execute("""SELECT w.*, p.first_name, p.last_name FROM wounds w JOIN patients p ON p.id = w.patient_id AND p.clinic_id = w.clinic_id
                           WHERE w.clinic_id = ? AND w.healed_at IS NULL ORDER BY w.found_at, w.id""", (cid,)):
        rs = reviews(db, cid, w["id"])
        last = rs[-1] if rs else None
        due = last["next_due"] if last else None
        out.append(dict(w, last=last, due=due, overdue=bool(due and due < now)))
    out.sort(key=lambda x: (0 if x["overdue"] else 1 if x["due"] else 2 if x["last"] else 3, x["due"] or "", x["found_at"]))
    return out
