"""Surgical counts for a theatre case (version 0.180): swabs, sharps and instruments.

The WHO Surgical Safety Checklist's sign out has the nurse confirm the "completion of instrument, sponge and needle counts". The Pennsylvania
Patient Safety Authority's advisory on retained surgical items (2009, after the American College of Surgeons, AORN and the Joint Commission)
counts all sponges, sharps and instruments before the procedure "to establish a baseline", adds any item put on the field during surgery, and
counts again before closing a cavity, before wound closure, at skin closure and when the scrub or circulating person is relieved; counts are
done by two team members; a count that is wrong means the wound is not closed until a thorough search, with a radiograph of the field, and the
item found before the person leaves.

Here, while the person is in theatre and before the sign out check, a clinician records the baseline (once), any items added, and closing
counts at those points. Each count is made by two people: the one recording it and a second clinician named on it. A closing count is correct
when each of the three numbers equals the baseline plus what was added. A wrong count can be followed by a new count that is correct, or a
dentist or a manager (the surgeon here) records how it was resolved: the item found, or a radiograph that shows nothing left, with a note.

Once a baseline exists, the sign out check is refused until the last closing count is correct or resolved. A case with no baseline can still
be signed out, as before, and the counts page and report show that no count was made. The audit trail carries no numbers typed and no notes."""
from . import audit, permissions
from .theatre import TheatreError, _now, _time
from .timeutil import parse_dt, to_str

KINDS = {"baseline": "Baseline count", "added": "Items added", "closing": "Closing count"}
STAGES = {"cavity": "Before closing a cavity", "wound": "Before wound closure", "skin": "At skin closure", "handover": "Staff handover"}
HOW = {"found": "Item found and accounted for", "xray_clear": "Radiograph shows no item left"}
ITEMS = ("swabs", "sharps", "instruments")
ITEM_WORDS = {"swabs": "Swabs", "sharps": "Sharps", "instruments": "Instruments"}
IN_ROOM = ("in_theatre", "operating", "finished")
MAX_ITEMS, MAX_NOTE = 9999, 300


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _case(db, cid, case_id):
    row = db.execute("SELECT * FROM theatre_cases WHERE id = ? AND clinic_id = ?", (case_id, cid)).fetchone() if _id(case_id) else None
    if not row:
        raise TheatreError("That case was not found.")
    return row


def _open(db, cid, case_id):
    row = _case(db, cid, case_id)
    if row["status"] not in IN_ROOM:
        raise TheatreError("Counts are made while the person is in theatre.")
    if row["signed_out_at"]:
        raise TheatreError("The sign out check is done. Counts come before it.")
    return row


def _numbers(values):
    out = []
    for name in ITEMS:
        v = values.get(name)
        if not _id(v) or not 0 <= v <= MAX_ITEMS:
            raise TheatreError("Give each number as a whole number from 0 to 9999.")
        out.append(v)
    return out


def _checker(db, cid, user, checked_by):
    if not _id(checked_by) or checked_by == user["id"]:
        raise TheatreError("Name the second person who counted with you.")
    other = db.execute("SELECT * FROM users WHERE id = ? AND clinic_id = ? AND active = 1", (checked_by, cid)).fetchone()
    if not other or not permissions.can_clinical(other):
        raise TheatreError("Name the second person who counted with you.")
    return other["id"]


def _when(at, now, case):
    when = now if at in (None, "") else _time(at)
    if when > now:
        raise TheatreError("The time cannot be in the future.")
    if when < parse_dt(case["patient_in_at"]):
        raise TheatreError("The time cannot be before the person came into theatre.")
    return when


def counts(db, cid, case_id):
    return db.execute("""SELECT c.*, a.display_name AS counted_name, b.display_name AS checked_name FROM theatre_counts c
                         LEFT JOIN users a ON a.id = c.counted_by LEFT JOIN users b ON b.id = c.checked_by
                         WHERE c.clinic_id = ? AND c.case_id = ? ORDER BY c.id""", (cid, case_id)).fetchall()


def expected(db, cid, case_id):
    """The numbers a closing count should reach: the baseline plus what was added, or None before a baseline."""
    rows = db.execute("SELECT * FROM theatre_counts WHERE clinic_id = ? AND case_id = ? AND kind IN ('baseline','added')", (cid, case_id)).fetchall()
    if not any(r["kind"] == "baseline" for r in rows):
        return None
    return {name: sum(r[name] for r in rows) for name in ITEMS}


def record(db, clinic, user, case_id, kind, values, checked_by, stage="", at=None, now=None):
    """Record one count. values: {"swabs": n, "sharps": n, "instruments": n}. Returns the count's id."""
    cid, now = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise TheatreError("Only clinical staff can record a count.")
    case = _open(db, cid, case_id)
    if kind not in KINDS:
        raise TheatreError("Pick what kind of count this is.")
    stage = stage if isinstance(stage, str) else ""
    if kind == "closing":
        if stage not in STAGES:
            raise TheatreError("Pick when the closing count is made, from the list.")
    else:
        stage = ""
    nums = _numbers(values or {})
    checker = _checker(db, cid, user, checked_by)
    when = _when(at, now, case)
    want = expected(db, cid, case_id)
    if kind == "baseline" and want is not None:
        raise TheatreError("The baseline count is already recorded.")
    if kind != "baseline" and want is None:
        raise TheatreError("Record the baseline count first.")
    if kind == "added" and not any(nums):
        raise TheatreError("Give at least one item added.")
    correct = None
    if kind == "closing":
        correct = 1 if nums == [want[name] for name in ITEMS] else 0
    count_id = db.execute("""INSERT INTO theatre_counts(clinic_id, case_id, patient_id, kind, stage, swabs, sharps, instruments, correct, counted_by,
                             checked_by, counted_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                          (cid, case_id, case["patient_id"], kind, stage, *nums, correct, user["id"], checker, to_str(when))).lastrowid
    audit.log(db, cid, user["id"], "theatre.count_" + kind, "theatre_case", case_id, "wrong" if correct == 0 else "")
    return count_id


def resolve(db, clinic, user, count_id, how, note, now=None):
    """Record how a wrong closing count was resolved. A dentist or a manager (the surgeon) only."""
    cid = clinic["id"]
    if not permissions.can_sign(user):
        raise TheatreError("Only a dentist or a manager can record how a wrong count was resolved.")
    row = db.execute("SELECT * FROM theatre_counts WHERE id = ? AND clinic_id = ?", (count_id, cid)).fetchone() if _id(count_id) else None
    if not row:
        raise TheatreError("That count was not found.")
    if row["kind"] != "closing" or row["correct"] != 0:
        raise TheatreError("Only a wrong closing count needs resolving.")
    _open(db, cid, row["case_id"])
    if db.execute("SELECT 1 FROM theatre_count_resolutions WHERE count_id = ?", (row["id"],)).fetchone():
        raise TheatreError("This count is already resolved.")
    if how not in HOW:
        raise TheatreError("Pick how it was resolved, from the list.")
    note = " ".join(note.split()) if isinstance(note, str) else ""
    if not note:
        raise TheatreError("Write what was done.")
    if len(note) > MAX_NOTE:
        raise TheatreError("Keep the note to 300 characters or fewer.")
    db.execute("""INSERT INTO theatre_count_resolutions(clinic_id, case_id, count_id, how, note, resolved_by) VALUES (?,?,?,?,?,?)""",
               (cid, row["case_id"], row["id"], how, note, user["id"]))
    audit.log(db, cid, user["id"], "theatre.count_resolved", "theatre_case", row["case_id"], how)


def state(db, cid, case_id):
    """'none' (no baseline), 'baseline' (no closing count yet), 'correct', 'resolved' or 'wrong', from the last closing count."""
    if expected(db, cid, case_id) is None:
        return "none"
    last = db.execute("""SELECT c.*, r.id AS resolution_id FROM theatre_counts c LEFT JOIN theatre_count_resolutions r ON r.count_id = c.id
                         WHERE c.clinic_id = ? AND c.case_id = ? AND c.kind = 'closing' ORDER BY c.id DESC LIMIT 1""", (cid, case_id)).fetchone()
    if not last:
        return "baseline"
    if last["correct"]:
        return "correct"
    return "resolved" if last["resolution_id"] else "wrong"


STATE_WORDS = {"none": "No count recorded", "baseline": "No closing count yet", "correct": "Counts correct", "resolved": "Wrong count resolved",
               "wrong": "Count does not match"}
GATE = {"baseline": "Do the closing count before the sign out check.",
        "wrong": "The closing count does not match. Search, count again, or have a dentist or a manager record how it was resolved."}


def gate(db, cid, case_id):
    """Called before the sign out check: refused while counts are open or wrong."""
    s = state(db, cid, case_id)
    if s in GATE:
        raise TheatreError(GATE[s])


def resolutions(db, cid, case_id):
    return {r["count_id"]: r for r in db.execute("""SELECT r.*, u.display_name AS resolved_name FROM theatre_count_resolutions r
                                                   LEFT JOIN users u ON u.id = r.resolved_by WHERE r.clinic_id = ? AND r.case_id = ?""", (cid, case_id))}


def report(db, cid, start, end):
    """For cases signed out between two days: how many had counts, how many had a wrong count, and how many were resolved by a radiograph."""
    rows = db.execute("""SELECT id FROM theatre_cases WHERE clinic_id = ? AND signed_out_at IS NOT NULL
                         AND substr(signed_out_at, 1, 10) BETWEEN ? AND ?""", (cid, start, end)).fetchall()
    out = {"signed_out": len(rows), "counted": 0, "wrong": 0, "xray": 0}
    for r in rows:
        if expected(db, cid, r["id"]) is not None:
            out["counted"] += 1
        if db.execute("SELECT 1 FROM theatre_counts WHERE case_id = ? AND correct = 0", (r["id"],)).fetchone():
            out["wrong"] += 1
        if db.execute("SELECT 1 FROM theatre_count_resolutions WHERE case_id = ? AND how = 'xray_clear'", (r["id"],)).fetchone():
            out["xray"] += 1
    out["not_counted"] = out["signed_out"] - out["counted"]
    return out
