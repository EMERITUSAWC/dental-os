"""The anaesthetic record for a theatre case (version 0.162), after the WHO-WFSA International Standards for a Safe Practice of Anaesthesia
(Gelb and others, Canadian Journal of Anesthesia 2018).

The standards ask that each anaesthetic is recorded with the pre-anaesthesia assessment, the plan and any complications; that consent is taken
and the equipment and medicines checked before the anaesthetic starts; that oxygenation and heart rate are watched all the time with a pulse
oximeter, and blood pressure measured at least every five minutes, more often if the person is unstable; and that the person is handed over in a
recovery area with what the team needs to know, pain included.

So the record keeps, in order: the assessment (ASA class 1 to 6, an emergency mark, a difficult airway mark, consent, the plan and a short note),
the equipment check, the start of the anaesthetic, readings (oxygen saturation and heart rate each time; blood pressure, end-tidal carbon dioxide
and temperature when taken), the drugs given, the end of the anaesthetic with any complications, and the handover to a named member of staff with
a pain score. The anaesthetic cannot start before the assessment, consent and the check, nor before the person is in theatre. The record shows
every gap of more than five minutes without a blood pressure between the start and the end. Audit entries say what happened, never a reading,
a drug, a note or a complication."""

from . import audit, permissions
from .theatre import TheatreError, _time, _now
from .timeutil import parse_dt, parse_date, to_str

PLANS = {"general": "General anaesthesia", "spinal": "Spinal", "epidural": "Epidural", "block": "Regional nerve block", "sedation": "Sedation",
         "local": "Local anaesthesia with monitoring"}
ASA = {1: "ASA 1: healthy", 2: "ASA 2: mild systemic disease", 3: "ASA 3: severe systemic disease", 4: "ASA 4: a constant threat to life",
       5: "ASA 5: not expected to survive without the operation", 6: "ASA 6: brain-dead organ donor"}
MISSING = {"assessment": "No assessment", "check": "No equipment check", "start": "Anaesthetic not started", "end": "Anaesthetic not ended",
           "handover": "Not handed over"}
BP_EVERY, MAX_NOTE, MAX_COMPLICATIONS, MAX_DRUG, MAX_DOSE = 5, 300, 500, 60, 30
IN_ROOM = ("in_theatre", "operating", "finished")


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _text(value, limit, message):
    value = value.strip() if isinstance(value, str) else ""
    if len(value) > limit:
        raise TheatreError(message)
    return value


def _clinical(user):
    if not permissions.can_clinical(user):
        raise TheatreError("Only clinical staff can write the anaesthetic record.")


def _case(db, cid, case_id):
    row = db.execute("SELECT * FROM theatre_cases WHERE id = ? AND clinic_id = ?", (case_id, cid)).fetchone() if _id(case_id) else None
    if not row:
        raise TheatreError("That case was not found.")
    if row["status"] == "cancelled":
        raise TheatreError("That case is cancelled.")
    return row


def _record(db, cid, case_id):
    return db.execute("SELECT * FROM anaesthetic_records WHERE clinic_id = ? AND case_id = ?", (cid, case_id)).fetchone()


def _must(db, cid, case_id):
    rec = _record(db, cid, case_id)
    if not rec:
        raise TheatreError("Record the assessment first.")
    return rec


def _when(at, now, floor=None, too_early="The time cannot be before the step before it."):
    when = now.replace(second=0, microsecond=0) if at in (None, "") else _time(at)
    if when > now:
        raise TheatreError("The time cannot be in the future.")
    if floor and when < parse_dt(floor):
        raise TheatreError(too_early)
    return when


def assess(db, clinic, user, case_id, asa, emergency, airway_difficult, consent, plan, note="", at=None, now=None):
    """Record or replace the pre-anaesthesia assessment. It can be changed until the anaesthetic starts."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    case = _case(db, cid, case_id)
    if case["status"] == "done":
        raise TheatreError("The person has left the theatre.")
    if not _id(asa) or asa not in ASA:
        raise TheatreError("Pick the ASA class, from 1 to 6.")
    if consent is not True:
        raise TheatreError("Consent must be taken before an anaesthetic.")
    if not isinstance(plan, str) or plan not in PLANS:
        raise TheatreError("Pick the anaesthetic plan, from the list.")
    note = _text(note, MAX_NOTE, "Keep the note to 300 characters or fewer.")
    when = _when(at, now)
    rec = _record(db, cid, case_id)
    if rec and rec["induced_at"]:
        raise TheatreError("The anaesthetic has started; the assessment can no longer change.")
    args = (int(asa), 1 if emergency else 0, 1 if airway_difficult else 0, plan, note, user["id"], to_str(when))
    if rec:
        db.execute("""UPDATE anaesthetic_records SET asa = ?, emergency = ?, airway_difficult = ?, consent = 1, plan = ?, plan_note = ?, assessed_by = ?,
                      assessed_at = ? WHERE id = ? AND clinic_id = ?""", args + (rec["id"], cid))
        rid = rec["id"]
    else:
        rid = db.execute("""INSERT INTO anaesthetic_records(clinic_id, case_id, asa, emergency, airway_difficult, consent, plan, plan_note, assessed_by,
                            assessed_at) VALUES (?,?,?,?,?,1,?,?,?,?)""", (cid, case_id) + args).lastrowid
    audit.log(db, cid, user["id"], "anaesthesia.assess", "theatre_case", case_id, "")
    return rid


def check(db, clinic, user, case_id, at=None, now=None):
    """The equipment and medicines are checked before the anaesthetic."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    _case(db, cid, case_id)
    rec = _must(db, cid, case_id)
    if rec["induced_at"]:
        raise TheatreError("The anaesthetic has started; the check comes before it.")
    when = _when(at, now)
    db.execute("UPDATE anaesthetic_records SET checked_by = ?, checked_at = ? WHERE id = ? AND clinic_id = ?", (user["id"], to_str(when), rec["id"], cid))
    audit.log(db, cid, user["id"], "anaesthesia.check", "theatre_case", case_id, "")


def start(db, clinic, user, case_id, at=None, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    case = _case(db, cid, case_id)
    rec = _must(db, cid, case_id)
    if rec["induced_at"]:
        raise TheatreError("The anaesthetic has already started.")
    if not rec["checked_at"]:
        raise TheatreError("Check the equipment and medicines first.")
    if case["status"] not in IN_ROOM:
        raise TheatreError("The person must be in theatre before the anaesthetic starts.")
    when = _when(at, now, case["patient_in_at"], "The anaesthetic cannot start before the person came into theatre.")
    if when < parse_dt(rec["assessed_at"]) or when < parse_dt(rec["checked_at"]):
        raise TheatreError("The anaesthetic cannot start before the assessment and the check.")
    db.execute("UPDATE anaesthetic_records SET induced_at = ?, induced_by = ? WHERE id = ? AND clinic_id = ?", (to_str(when), user["id"], rec["id"], cid))
    audit.log(db, cid, user["id"], "anaesthesia.start", "theatre_case", case_id, "")


def _window(rec, at, now):
    if not rec["induced_at"]:
        raise TheatreError("Start the anaesthetic first.")
    when = _when(at, now, rec["induced_at"], "The time cannot be before the anaesthetic started.")
    if rec["emerged_at"] and when > parse_dt(rec["emerged_at"]):
        raise TheatreError("The time cannot be after the anaesthetic ended.")
    return when


def _whole(value, low, high, message):
    if value in (None, ""):
        return None
    if not _id(value) or not low <= value <= high:
        raise TheatreError(message)
    return value


def add_reading(db, clinic, user, case_id, spo2, heart_rate, systolic=None, diastolic=None, etco2=None, temp=None, at=None, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    _case(db, cid, case_id)
    rec = _must(db, cid, case_id)
    when = _window(rec, at, now)
    if _whole(spo2, 50, 100, "Give the oxygen saturation as a whole number from 50 to 100.") is None:
        raise TheatreError("Give the oxygen saturation as a whole number from 50 to 100.")
    if _whole(heart_rate, 20, 250, "Give the heart rate as a whole number from 20 to 250.") is None:
        raise TheatreError("Give the heart rate as a whole number from 20 to 250.")
    systolic = _whole(systolic, 40, 300, "Give the systolic pressure as a whole number from 40 to 300.")
    diastolic = _whole(diastolic, 20, 200, "Give the diastolic pressure as a whole number from 20 to 200.")
    if (systolic is None) != (diastolic is None):
        raise TheatreError("Give both blood pressure numbers, or neither.")
    if systolic is not None and diastolic >= systolic:
        raise TheatreError("The diastolic pressure must be below the systolic.")
    etco2 = _whole(etco2, 0, 150, "Give the end-tidal carbon dioxide in mmHg, from 0 to 150.")
    if temp in (None, ""):
        temp = None
    else:
        try:
            temp = round(float(temp), 1)
        except (TypeError, ValueError):
            raise TheatreError("Give the temperature in °C, from 30 to 45.")
        if not 30 <= temp <= 45:
            raise TheatreError("Give the temperature in °C, from 30 to 45.")
    if db.execute("SELECT 1 FROM anaesthetic_readings WHERE clinic_id = ? AND record_id = ? AND at = ?", (cid, rec["id"], to_str(when))).fetchone():
        raise TheatreError("There is already a reading at that minute.")
    rid = db.execute("""INSERT INTO anaesthetic_readings(clinic_id, record_id, at, spo2, heart_rate, systolic, diastolic, etco2, temp, recorded_by)
                        VALUES (?,?,?,?,?,?,?,?,?,?)""", (cid, rec["id"], to_str(when), spo2, heart_rate, systolic, diastolic, etco2, temp, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "anaesthesia.reading", "theatre_case", case_id, "")
    return rid


def add_drug(db, clinic, user, case_id, drug, dose, at=None, now=None, item_id=None, qty=None):
    """Record a drug given. With item_id (a consumable on the theatre price list) and qty, it is also taken from stock (0.227)."""
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    _case(db, cid, case_id)
    rec = _must(db, cid, case_id)
    when = _window(rec, at, now)
    drug = _text(drug, MAX_DRUG, "Keep the drug name to 60 characters or fewer.")
    dose = _text(dose, MAX_DOSE, "Keep the dose to 30 characters or fewer.")
    if not drug or not dose:
        raise TheatreError("Give the drug and the dose.")
    use_id = None
    if item_id is not None:
        from . import theatreitems as TI
        price = db.execute("SELECT kind FROM theatre_item_prices WHERE clinic_id = ? AND item_id = ? AND active = 1", (cid, item_id)).fetchone() \
            if _id(item_id) else None
        if not price or price["kind"] != "consumable":
            raise TheatreError("Pick a consumable from the theatre price list for the stock.")
        use_id = TI.use(db, clinic, user, case_id, item_id, qty, now=now)
    did = db.execute("INSERT INTO anaesthetic_drugs(clinic_id, record_id, at, drug, dose, recorded_by, theatre_use_id) VALUES (?,?,?,?,?,?,?)",
                     (cid, rec["id"], to_str(when), drug, dose, user["id"], use_id)).lastrowid
    audit.log(db, cid, user["id"], "anaesthesia.drug", "theatre_case", case_id, "")
    return did


def end(db, clinic, user, case_id, complications="", at=None, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    _case(db, cid, case_id)
    rec = _must(db, cid, case_id)
    if not rec["induced_at"]:
        raise TheatreError("Start the anaesthetic first.")
    if rec["emerged_at"]:
        raise TheatreError("The anaesthetic has already ended.")
    when = _when(at, now, rec["induced_at"], "The end cannot be before the start.")
    last = db.execute("SELECT MAX(at) FROM (SELECT at FROM anaesthetic_readings WHERE clinic_id = ? AND record_id = ? UNION ALL "
                      "SELECT at FROM anaesthetic_drugs WHERE clinic_id = ? AND record_id = ?) x", (cid, rec["id"], cid, rec["id"])).fetchone()[0]
    if last and to_str(when) < last:
        raise TheatreError("The end cannot be before the last reading or drug.")
    words = _text(complications, MAX_COMPLICATIONS, "Keep the complications to 500 characters or fewer.")
    db.execute("UPDATE anaesthetic_records SET emerged_at = ?, complications = ? WHERE id = ? AND clinic_id = ?", (to_str(when), words, rec["id"], cid))
    audit.log(db, cid, user["id"], "anaesthesia.end", "theatre_case", case_id, "complications" if words else "")


def handover(db, clinic, user, case_id, to_user_id, pain, at=None, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    _clinical(user)
    _case(db, cid, case_id)
    rec = _must(db, cid, case_id)
    if not rec["emerged_at"]:
        raise TheatreError("End the anaesthetic first.")
    if rec["handed_over_at"]:
        raise TheatreError("The person has already been handed over.")
    other = db.execute("SELECT * FROM users WHERE id = ? AND clinic_id = ? AND active = 1", (to_user_id, cid)).fetchone() if _id(to_user_id) else None
    if not other or not permissions.can_clinical(other):
        raise TheatreError("Pick the member of clinical staff taking over.")
    if other["id"] == user["id"]:
        raise TheatreError("Hand over to someone else.")
    if not _id(pain) or not 0 <= pain <= 10:
        raise TheatreError("Give the pain score from 0 to 10.")
    when = _when(at, now, rec["emerged_at"], "The handover cannot be before the anaesthetic ended.")
    db.execute("UPDATE anaesthetic_records SET handed_over_at = ?, handed_to = ?, handed_by = ?, pain_score = ? WHERE id = ? AND clinic_id = ?",
               (to_str(when), other["id"], user["id"], pain, rec["id"], cid))
    audit.log(db, cid, user["id"], "anaesthesia.handover", "theatre_case", case_id, "")


def bp_gaps(readings, started, ended):
    """Gaps of more than five minutes without a blood pressure, from the start of the anaesthetic to its end (or to `ended` if it goes on):
    a list of (from, to, minutes)."""
    marks = [parse_dt(started)] + [parse_dt(r["at"]) for r in readings if r["systolic"] is not None] + [parse_dt(ended)]
    marks.sort()
    out = []
    for a, b in zip(marks, marks[1:]):
        minutes = int((b - a).total_seconds() // 60)
        if minutes > BP_EVERY:
            out.append((to_str(a), to_str(b), minutes))
    return out


def missing(rec):
    if not rec:
        return ["assessment", "check", "start", "end", "handover"]
    out = []
    for key, column in (("check", "checked_at"), ("start", "induced_at"), ("end", "emerged_at"), ("handover", "handed_over_at")):
        if not rec[column]:
            out.append(key)
    return out


def for_case(db, clinic, case_id, now=None):
    cid, now = clinic["id"], _now(clinic, now)
    rec = _record(db, cid, case_id)
    if not rec:
        return {"record": None, "readings": [], "drugs": [], "gaps": [], "missing": missing(None)}
    readings = [dict(r) for r in db.execute("SELECT * FROM anaesthetic_readings WHERE clinic_id = ? AND record_id = ? ORDER BY at", (cid, rec["id"]))]
    drugs = [dict(d) for d in db.execute("""SELECT d.*, u.qty AS stock_qty, u.status AS stock_status, si.name AS stock_item FROM anaesthetic_drugs d
                                             LEFT JOIN theatre_item_uses u ON u.id = d.theatre_use_id LEFT JOIN stock_items si ON si.id = u.item_id
                                             WHERE d.clinic_id = ? AND d.record_id = ? ORDER BY d.at, d.id""", (cid, rec["id"]))]
    gaps = []
    if rec["induced_at"]:
        gaps = bp_gaps(readings, rec["induced_at"], rec["emerged_at"] or to_str(now.replace(second=0, microsecond=0)))
    names = {u["id"]: u["display_name"] for u in db.execute("SELECT id, display_name FROM users WHERE clinic_id = ?", (cid,))}
    r = dict(rec)
    r["handed_to_name"] = names.get(rec["handed_to"], "")
    return {"record": r, "readings": readings, "drugs": drugs, "gaps": gaps, "missing": missing(rec)}


def report(db, clinic, start, end):
    """Cases done (the person left theatre) with a planned start between two dates, at most a year apart: how many have a record, an assessment
    and check before the start, no blood pressure gap, a handover, and a complication."""
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise TheatreError("Give both dates as 2026-12-31.")
    if last < first:
        raise TheatreError("The end date must not be before the start date.")
    if (last - first).days > 366:
        raise TheatreError("Pick a range of one year or less.")
    cid = clinic["id"]
    cases = db.execute("""SELECT c.id, r.id AS rid, r.induced_at, r.emerged_at, r.handed_over_at, r.complications FROM theatre_cases c
                          LEFT JOIN anaesthetic_records r ON r.case_id = c.id AND r.clinic_id = c.clinic_id
                          WHERE c.clinic_id = ? AND c.status = 'done' AND substr(c.planned_start, 1, 10) BETWEEN ? AND ?""",
                       (cid, first.isoformat(), last.isoformat())).fetchall()
    out = {"done": len(cases), "recorded": 0, "complete": 0, "no_gap": 0, "handed_over": 0, "complications": 0}
    for c in cases:
        if not c["rid"]:
            continue
        out["recorded"] += 1
        if c["induced_at"] and c["emerged_at"]:
            out["complete"] += 1
            readings = db.execute("SELECT at, systolic FROM anaesthetic_readings WHERE clinic_id = ? AND record_id = ?", (cid, c["rid"])).fetchall()
            out["no_gap"] += not bp_gaps(readings, c["induced_at"], c["emerged_at"])
        out["handed_over"] += bool(c["handed_over_at"])
        out["complications"] += bool(c["complications"])
    return out
