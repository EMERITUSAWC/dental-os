"""Medicines reconciliation on admission (version 0.202).

When a person is admitted, the medicines they were taking at home are listed from more than one source and checked against what is charted on
the ward, so that nothing is left out, doubled or given at the wrong dose. NICE (quality standard QS120, statement 4, from guideline NG5) asks
that people who are inpatients in an acute setting have a reconciled list of their medicines within 24 hours of admission, with the sources
used, each medicine's name, dose, how often and route, and any differences found and changes made.

Clinical staff start a reconciliation for an inpatient stay while the person is here, tick the sources used (the medicines the person brought
in, the family doctor's record, a repeat prescription slip, earlier hospital records, the community pharmacy's history, a care home's medicines
chart, or asking the person or family), and list each medicine with its dose, how often, route, what is to happen to it in hospital (continue,
continue with a change, hold for now, or stop) and whether a difference was found between sources or with the ward chart. A line can be taken
off while the list is open. The list is finished with at least one source, and with at least one medicine or a tick that the person takes
none. A finished list cannot be changed; a dentist or a manager strikes out one made by mistake, with a reason, and a new one can then be
started. The change on the ward chart itself is made on the ward medicines page by the prescriber.

A manager sets within how many hours of admission a list should be finished, from 1 to 168. No number is built in: NICE says 24 hours, and
each hospital sets its own policy. Without a setting, nothing is marked due.

The board lists every inpatient who is here with the hours since admission, the state of the list and a mark when it is due. The report gives,
for a range of up to a year, the inpatient stays that began, how many have a finished list, how many within the set time, the medicines by what
is to happen to them, and the differences found. Struck-out lists are left out.

Medicine names, doses and how often are typed by staff: they are shown as plain text and never written to the audit trail, which says what
happened, with a count, a choice from a list or a reason."""
from datetime import timedelta

from . import audit
from .billing import _begin
from .permissions import can_clinical, can_sign
from .timeutil import now_local, parse_date, parse_dt, to_str

SOURCES = {"brought_in": "Medicines the person brought in", "family_doctor": "Family doctor's record",
           "repeat_slip": "Repeat prescription slip", "hospital_record": "Earlier hospital records",
           "pharmacy": "Community pharmacy's history", "care_home": "Care home medicines chart",
           "person": "Asked the person or family"}
ROUTES = {"oral": "By mouth", "sublingual": "Under the tongue", "inhaled": "Inhaled", "nasal": "In the nose", "eye": "In the eye",
          "ear": "In the ear", "skin": "On the skin", "rectal": "Rectal", "vaginal": "Vaginal", "subcutaneous": "Under the skin (injection)",
          "intramuscular": "Into a muscle (injection)", "intravenous": "Into a vein", "other": "Another route"}
ACTIONS = {"continue": "Continue in hospital", "change": "Continue with a change", "hold": "Hold for now", "stop": "Stop"}
STRIKE_REASONS = {"wrong_person": "Recorded for the wrong person", "entered_in_error": "Entered in error"}
STATES = {"none": "Not started", "open": "Started", "done": "Finished"}
TIME_HELP = "Give the time as 2026-12-31 14:30."
MAX_HOURS, MAX_DAYS, MAX_ITEMS = 168, 366, 60
NAME_MAX, TEXT_MAX = 120, 60


class RecError(Exception):
    pass


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _when(text, now):
    if text is None or (isinstance(text, str) and not text.strip()):
        return now
    if not isinstance(text, str):
        raise RecError(TIME_HELP)
    text = text.strip().replace("T", " ")
    try:
        when = parse_dt(text)
    except ValueError:
        raise RecError(TIME_HELP)
    if to_str(when) != text:
        raise RecError(TIME_HELP)
    if when > now:
        raise RecError("The time cannot be in the future.")
    return when


def _text(value, most, too_long, empty=None):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise RecError("Give the medicine's details as text.")
    value = " ".join(value.split())
    if empty and not value:
        raise RecError(empty)
    if len(value) > most:
        raise RecError(too_long)
    return value


def stay(db, cid, visit_id):
    """An inpatient stay of the clinic's, with the person's name, or None."""
    if not _id(visit_id):
        return None
    return db.execute("""SELECT v.*, p.first_name, p.last_name, p.anonymised_on FROM visits v JOIN patients p ON p.id = v.patient_id
                         WHERE v.id = ? AND v.clinic_id = ? AND v.visit_type = 'inpatient'""", (visit_id, cid)).fetchone()


def get(db, cid, rec_id):
    return db.execute("SELECT * FROM med_reconciliations WHERE id = ? AND clinic_id = ?", (rec_id, cid)).fetchone() if _id(rec_id) else None


def item(db, cid, item_id):
    return db.execute("SELECT * FROM med_rec_items WHERE id = ? AND clinic_id = ?", (item_id, cid)).fetchone() if _id(item_id) else None


def live(db, cid, visit_id):
    """The reconciliation of a stay that is not struck out, or None."""
    return db.execute("SELECT * FROM med_reconciliations WHERE clinic_id = ? AND visit_id = ? AND void_reason = ''", (cid, visit_id)).fetchone()


def items(db, cid, rec_id):
    return [dict(r) for r in db.execute("SELECT * FROM med_rec_items WHERE clinic_id = ? AND reconciliation_id = ? ORDER BY id",
                                        (cid, rec_id)).fetchall()]


def sources(rec):
    return [s for s in (rec["sources"] or "").split(",") if s]


def _open(db, cid, rec_id, user):
    if not can_clinical(user):
        raise RecError("Only clinical staff can work on a medicines reconciliation.")
    rec = get(db, cid, rec_id)
    if not rec or rec["void_reason"]:
        raise RecError("That medicines reconciliation was not found.")
    if rec["status"] != "open":
        raise RecError("That medicines reconciliation is finished and cannot be changed.")
    return rec


def start(db, clinic, user, visit_id, now=None):
    """Start the medicines reconciliation for an inpatient stay. Returns its id."""
    cid, now = clinic["id"], _now(clinic, now)
    if not can_clinical(user):
        raise RecError("Only clinical staff can work on a medicines reconciliation.")
    v = stay(db, cid, visit_id)
    if not v:
        raise RecError("That inpatient stay was not found.")
    if v["status"] != "in":
        raise RecError("The person must be here as an inpatient.")
    if v["anonymised_on"]:
        raise RecError("That person has been anonymised.")
    if live(db, cid, v["id"]):
        raise RecError("That stay already has a medicines reconciliation.")
    _begin(db)
    new = db.execute("""INSERT INTO med_reconciliations(clinic_id, patient_id, visit_id, started_at, started_by) VALUES (?,?,?,?,?)""",
                     (cid, v["patient_id"], v["id"], to_str(now), user["id"])).lastrowid
    audit.log(db, cid, user["id"], "medrec.start", "patient", v["patient_id"], str(v["id"]))
    return new


def set_sources(db, clinic, user, rec_id, keys):
    """The sources the list was taken from, ticked from the list."""
    cid = clinic["id"]
    rec = _open(db, cid, rec_id, user)
    if not isinstance(keys, (list, tuple)) or any(not isinstance(k, str) or k not in SOURCES for k in keys):
        raise RecError("Pick the sources from the list.")
    chosen = [k for k in SOURCES if k in keys]
    _begin(db)
    db.execute("UPDATE med_reconciliations SET sources = ? WHERE id = ?", (",".join(chosen), rec["id"]))
    audit.log(db, cid, user["id"], "medrec.sources", "patient", rec["patient_id"], str(len(chosen)))


def add_item(db, clinic, user, rec_id, name, dose, frequency, route, action, difference=False, now=None):
    """One medicine the person was taking before admission. Returns its id."""
    cid, now = clinic["id"], _now(clinic, now)
    rec = _open(db, cid, rec_id, user)
    name = _text(name, NAME_MAX, "Keep the medicine's name to 120 characters.", "Give the medicine's name.")
    dose = _text(dose, TEXT_MAX, "Keep the dose to 60 characters.")
    frequency = _text(frequency, TEXT_MAX, "Keep how often to 60 characters.")
    if not isinstance(route, str) or route not in ROUTES:
        raise RecError("Pick the route from the list.")
    if not isinstance(action, str) or action not in ACTIONS:
        raise RecError("Pick what is to happen to the medicine, from the list.")
    if not isinstance(difference, bool):
        raise RecError("Say yes or no to a difference found.")
    if db.execute("SELECT COUNT(*) FROM med_rec_items WHERE reconciliation_id = ?", (rec["id"],)).fetchone()[0] >= MAX_ITEMS:
        raise RecError("A list can hold 60 medicines at most.")
    _begin(db)
    new = db.execute("""INSERT INTO med_rec_items(clinic_id, patient_id, reconciliation_id, name, dose, frequency, route, action, difference,
                        added_at, added_by) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, rec["patient_id"], rec["id"], name, dose, frequency, route, action, 1 if difference else 0, to_str(now),
                      user["id"])).lastrowid
    audit.log(db, cid, user["id"], "medrec.item", "patient", rec["patient_id"], action)
    return new


def remove_item(db, clinic, user, item_id):
    """Take a line off a list that is still open."""
    cid = clinic["id"]
    row = item(db, cid, item_id)
    if not row:
        raise RecError("That medicine was not found on the list.")
    rec = _open(db, cid, row["reconciliation_id"], user)
    _begin(db)
    db.execute("DELETE FROM med_rec_items WHERE id = ?", (row["id"],))
    audit.log(db, cid, user["id"], "medrec.item_remove", "patient", rec["patient_id"], row["action"])


def finish(db, clinic, user, rec_id, no_medicines=False, at=None, now=None):
    """The list is checked and finished: at least one source, and medicines or a tick that the person takes none."""
    cid, now = clinic["id"], _now(clinic, now)
    rec = _open(db, cid, rec_id, user)
    if not isinstance(no_medicines, bool):
        raise RecError("Say yes or no to the person taking no medicines.")
    if not sources(rec):
        raise RecError("Tick at least one source the list was taken from.")
    n = db.execute("SELECT COUNT(*) FROM med_rec_items WHERE reconciliation_id = ?", (rec["id"],)).fetchone()[0]
    if n and no_medicines:
        raise RecError("The list has medicines on it, so the person cannot be marked as taking none.")
    if not n and not no_medicines:
        raise RecError("Add the medicines, or tick that the person takes none.")
    when = _when(at, now)
    v = db.execute("SELECT arrived_at FROM visits WHERE id = ?", (rec["visit_id"],)).fetchone()
    if when < parse_dt(v["arrived_at"]):
        raise RecError("The list cannot be finished before the person was admitted.")
    _begin(db)
    db.execute("UPDATE med_reconciliations SET status = 'done', no_medicines = ?, done_at = ?, done_by = ? WHERE id = ?",
               (1 if no_medicines else 0, to_str(when), user["id"], rec["id"]))
    audit.log(db, cid, user["id"], "medrec.done", "patient", rec["patient_id"], str(n))


def strike(db, clinic, user, rec_id, reason, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    if not can_sign(user):
        raise RecError("Only a dentist or a manager can strike out a medicines reconciliation.")
    rec = get(db, cid, rec_id)
    if not rec:
        raise RecError("That medicines reconciliation was not found.")
    if rec["void_reason"]:
        raise RecError("That medicines reconciliation is already struck out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise RecError("Pick the reason for striking it out, from the list.")
    _begin(db)
    db.execute("UPDATE med_reconciliations SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ?",
               (reason, to_str(now), user["id"], rec["id"]))
    audit.log(db, cid, user["id"], "medrec.strike", "patient", rec["patient_id"], reason)


def set_hours(db, clinic, user, hours, now=None):
    """Within how many hours of admission the list should be finished; blank takes the setting off."""
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise RecError("Only a manager can set when a medicines reconciliation is due.")
    text = hours.strip() if isinstance(hours, str) else None
    if text == "":
        _begin(db)
        db.execute("DELETE FROM med_rec_settings WHERE clinic_id = ?", (cid,))
    else:
        if text is None or not (text.isascii() and text.isdigit()) or not 1 <= int(text) <= MAX_HOURS:
            raise RecError("Give the hours as a whole number from 1 to 168, or leave it blank.")
        _begin(db)
        db.execute("""INSERT INTO med_rec_settings(clinic_id, hours) VALUES (?,?)
                      ON CONFLICT(clinic_id) DO UPDATE SET hours = excluded.hours""", (cid, int(text)))
    audit.log(db, cid, user["id"], "medrec.hours", "clinic", cid, text or "none")


def hours(db, cid):
    row = db.execute("SELECT hours FROM med_rec_settings WHERE clinic_id = ?", (cid,)).fetchone()
    return row["hours"] if row else None


def history(db, cid, visit_id):
    """Every reconciliation of a stay, struck-out ones included, oldest first."""
    return [dict(r) for r in db.execute("""SELECT r.*, u.display_name AS done_name FROM med_reconciliations r LEFT JOIN users u ON u.id = r.done_by
                                           WHERE r.clinic_id = ? AND r.visit_id = ? ORDER BY r.id""", (cid, visit_id)).fetchall()]


def board(db, clinic, now=None):
    """Every inpatient who is here: hours since admission, the state of the list, and a mark when it is due."""
    cid, now = clinic["id"], _now(clinic, now)
    every = hours(db, cid)
    out = []
    for v in db.execute("""SELECT v.id, v.patient_id, v.arrived_at, p.first_name, p.last_name FROM visits v JOIN patients p ON p.id = v.patient_id
                           WHERE v.clinic_id = ? AND v.visit_type = 'inpatient' AND v.status = 'in' ORDER BY v.arrived_at, v.id""", (cid,)).fetchall():
        rec = live(db, cid, v["id"])
        state = rec["status"] if rec else "none"
        arrived = parse_dt(v["arrived_at"])
        out.append(dict(v, hours_in=max(0, int((now - arrived).total_seconds() // 3600)), state=state,
                        due=every is not None and state != "done" and now >= arrived + timedelta(hours=every)))
    return out


def report(db, clinic, start, end):
    """Inpatient stays that began from the first day to the last: how many, how many with a finished list, how many in the set time, the
    medicines by what is to happen to them, and the differences found."""
    cid = clinic["id"]
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise RecError("Give both dates as 2026-12-31.")
    if first.isoformat() != start or last.isoformat() != end:
        raise RecError("Give both dates as 2026-12-31.")
    if first > last:
        raise RecError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise RecError("Pick a range of one year or less.")
    every = hours(db, cid)
    stays = db.execute("""SELECT id, arrived_at FROM visits WHERE clinic_id = ? AND visit_type = 'inpatient' AND status IN ('in','finished')
                          AND substr(arrived_at, 1, 10) BETWEEN ? AND ?""", (cid, start, end)).fetchall()
    done = in_time = differences = 0
    actions = {}
    for v in stays:
        rec = db.execute("""SELECT * FROM med_reconciliations WHERE visit_id = ? AND void_reason = '' AND status = 'done'""", (v["id"],)).fetchone()
        if not rec:
            continue
        done += 1
        if every is not None and parse_dt(rec["done_at"]) <= parse_dt(v["arrived_at"]) + timedelta(hours=every):
            in_time += 1
        for r in db.execute("SELECT action, difference FROM med_rec_items WHERE reconciliation_id = ?", (rec["id"],)).fetchall():
            actions[r["action"]] = actions.get(r["action"], 0) + 1
            differences += r["difference"]
    return {"start": start, "end": end, "hours": every, "stays": len(stays), "done": done,
            "in_time": in_time if every is not None else None,
            "in_time_share": round(in_time * 100 / len(stays), 1) if every is not None and stays else None,
            "actions": actions, "differences": differences}
