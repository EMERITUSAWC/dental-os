"""The malaria test-and-treat register (version 0.129). For each suspected case a clinician records the test (rapid diagnostic test, microscopy, or
none), the result, how severe (uncomplicated or severe, for a positive or untested case), the treatment given and whether the person was referred.

WHO recommends a diagnostic test, by microscopy or RDT, for every suspected case before treatment; artemisinin-based combination therapy (ACT) for
uncomplicated malaria; and parenteral artesunate for severe malaria (parenteral artemether if artesunate is not available), with some countries
giving pre-referral artesunate by suppository or injection before a severely ill person is referred. So each case is marked when:
- an antimalarial was given without a test;
- an antimalarial was given after a negative test;
- a confirmed uncomplicated case did not get an ACT;
- a severe case got neither an injection of artesunate or artemether nor a referral.
The marks are prompts for the clinic's own quality checks, not orders: the clinician decides. The report gives the counts a district return asks
for: suspected, tested, positive (and under 5), the test positivity rate, severe cases, and the marks.
Audit entries say what happened and the result code, never a note.

0.140, supplies from stock: a manager links each kind of supply (the RDT kit, each antimalarial in the list, and SP for IPTp) to a stock item and
the units one use takes. Recording a case then takes an RDT kit for an RDT and the linked treatment, and an SP dose (services/iptp.py) takes the
SP, each from batches in date and not recalled, soonest expiry first. A case is refused when the stock is short, so the count never goes below
zero. Striking out a case or a dose puts the supplies back unless the person striking it says they were used. "Another antimalarial" and "No
antimalarial" take nothing."""
from datetime import date, timedelta

from . import audit, patients as P, permissions
from .maternity import STRIKE_REASONS, MaternityError as MalariaError, _date, _is_id, _note, _today

TESTS = {"rdt": "Rapid diagnostic test (RDT)", "microscopy": "Microscopy", "none": "No test"}
RESULTS = {"positive": "Positive", "negative": "Negative", "not_done": "Not tested"}
SEVERITY = {"uncomplicated": "Uncomplicated", "severe": "Severe"}
TREATMENTS = {"act": "ACT (artemisinin-based combination)", "artesunate_injection": "Artesunate injection", "artemether_injection": "Artemether injection",
              "rectal_artesunate": "Rectal artesunate before referral", "other_antimalarial": "Another antimalarial", "none": "No antimalarial"}
STOCK_KINDS = {"rdt": "RDT kit (one test)", "act": "ACT (one course)", "artesunate_injection": "Artesunate injection (one dose)",
               "artemether_injection": "Artemether injection (one dose)", "rectal_artesunate": "Rectal artesunate (one dose)", "sp": "SP for IPTp (one dose)"}
MARKS = {"untested": "Antimalarial without a test", "negative_treated": "Antimalarial after a negative test",
         "no_act": "Confirmed uncomplicated case without an ACT", "severe_unmanaged": "Severe case without an injection or a referral"}
UNDER_FIVE = 5
SEVERE_OK = ("artesunate_injection", "artemether_injection")


def marks_of(r):
    out = []
    given = r["treatment"] != "none"
    if r["test"] == "none" and given:
        out.append("untested")
    if r["result"] == "negative" and given:
        out.append("negative_treated")
    if r["result"] == "positive" and r["severity"] == "uncomplicated" and r["treatment"] != "act":
        out.append("no_act")
    if r["severity"] == "severe" and r["treatment"] not in SEVERE_OK and not r["referred"]:
        out.append("severe_unmanaged")
    return out


def _flag(value, words):
    if not isinstance(value, bool):
        raise MalariaError(words)
    return 1 if value else 0


def record(db, clinic, user, pid, test, result, treatment, severity="", referred=False, pregnant=False, seen_on=None, note="", now=None):
    """Record one suspected malaria case. Returns its id."""
    cid, today = clinic["id"], _today(clinic, now)
    person = P.get(db, cid, pid) if _is_id(pid) else None
    if not person:
        raise MalariaError("That person was not found.")
    if person["anonymised_on"]:
        raise MalariaError("That person has been anonymised.")
    day = today if seen_on in (None, "") else _date(seen_on)
    if day > today:
        raise MalariaError("The date cannot be in the future.")
    if test not in TESTS:
        raise MalariaError("Pick the test, from the list.")
    if result not in RESULTS:
        raise MalariaError("Pick the result, from the list.")
    if (test == "none") != (result == "not_done"):
        raise MalariaError("Give a result for a test, and Not tested when there was no test.")
    if result == "negative":
        if severity not in ("", None):
            raise MalariaError("A negative test has no severity.")
        severity = ""
    elif severity not in SEVERITY:
        raise MalariaError("Pick whether it is uncomplicated or severe.")
    if treatment not in TREATMENTS:
        raise MalariaError("Pick the treatment, from the list.")
    ref, preg = _flag(referred, "Say yes or no for the referral."), _flag(pregnant, "Say yes or no for pregnancy.")
    age = None
    try:
        born = date.fromisoformat((person["dob"] or "")[:10])
    except ValueError:
        born = None
    if born:
        if day < born:
            raise MalariaError("The date cannot be before the birth.")
        age = day.year - born.year - ((day.month, day.day) < (born.month, born.day))
    if db.execute("SELECT 1 FROM malaria_cases WHERE clinic_id = ? AND patient_id = ? AND seen_on = ? AND void_reason = ''",
                  (cid, pid, day.isoformat())).fetchone():
        raise MalariaError("A malaria case is already recorded for this person on that day.")
    text = _note(note, 300)
    mid = db.execute("""INSERT INTO malaria_cases(clinic_id, patient_id, seen_on, age_years, pregnant, test, result, severity, treatment, referred, note,
                        recorded_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, pid, day.isoformat(), age, preg, test, result, severity, treatment, ref, text, user["id"])).lastrowid
    for kind in (["rdt"] if test == "rdt" else []) + ([treatment] if treatment in STOCK_KINDS else []):
        for move_id in take_supply(db, clinic, user, kind, "Malaria"):
            db.execute("INSERT INTO malaria_case_moves(clinic_id, case_id, move_id, kind) VALUES (?,?,?,?)", (cid, mid, move_id, kind))
    audit.log(db, cid, user["id"], "malaria.case", "malaria_case", mid, result)
    return mid


def strike(db, clinic, user, case_id, reason, now=None, put_back=True):
    cid, today = clinic["id"], _today(clinic, now)
    row = db.execute("SELECT * FROM malaria_cases WHERE id = ? AND clinic_id = ?", (case_id, cid)).fetchone() if _is_id(case_id) else None
    if not row or row["void_reason"]:
        raise MalariaError("That case was not found.")
    if row["recorded_by"] != user["id"] and not permissions.can_sign(user):
        raise MalariaError("Only the person who recorded it, a dentist or a manager can strike it out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise MalariaError("Pick why it is struck out, from the list.")
    db.execute("UPDATE malaria_cases SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ?",
               (reason, today.isoformat(), user["id"], case_id, cid))
    if not isinstance(put_back, bool):
        raise MalariaError("Say whether the supplies go back into stock.")
    if put_back:
        for m in db.execute("SELECT move_id FROM malaria_case_moves WHERE clinic_id = ? AND case_id = ?", (cid, case_id)).fetchall():
            put_back_move(db, clinic, user, m["move_id"], "Malaria case struck out")
    audit.log(db, cid, user["id"], "malaria.strike", "malaria_case", case_id, reason)


# ----------------------------------------------------------------------------------------------------------------------------- supplies from stock (0.140)
def link_stock(db, clinic, user, kind, item_id, quantity=1):
    """A manager links a kind of supply to a stock item and the units one use takes, or unlinks it (item_id None)."""
    from . import stock
    cid = clinic["id"]
    if user["role"] != "manager":
        raise MalariaError("Only a manager can link supplies to stock.")
    if kind not in STOCK_KINDS:
        raise MalariaError("Pick the supply, from the list.")
    if item_id is None:
        db.execute("DELETE FROM malaria_stock_links WHERE clinic_id = ? AND kind = ?", (cid, kind))
        audit.log(db, cid, user["id"], "malaria.stock_link", "malaria_stock", None, f"{kind} unlinked")
        return
    item = stock.get_item(db, cid, item_id) if _is_id(item_id) else None
    if not item or not item["active"]:
        raise MalariaError("Pick a stock item that is in use.")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or not 1 <= quantity <= 100:
        raise MalariaError("Give the units one use takes as a whole number from 1 to 100.")
    db.execute("DELETE FROM malaria_stock_links WHERE clinic_id = ? AND kind = ?", (cid, kind))
    db.execute("INSERT INTO malaria_stock_links(clinic_id, kind, stock_item_id, quantity) VALUES (?,?,?,?)", (cid, kind, item_id, quantity))
    audit.log(db, cid, user["id"], "malaria.stock_link", "malaria_stock", None, f"{kind} linked")


def stock_links(db, cid):
    return {r["kind"]: dict(r) for r in db.execute("""SELECT l.*, i.name AS item_name, i.unit FROM malaria_stock_links l
                                                       JOIN stock_items i ON i.id = l.stock_item_id AND i.clinic_id = l.clinic_id WHERE l.clinic_id = ?""", (cid,))}


def take_supply(db, clinic, user, kind, note):
    """Take one use of a linked supply from stock. Returns the stock move ids, or [] when the kind is not linked."""
    from . import stock
    link = db.execute("SELECT * FROM malaria_stock_links WHERE clinic_id = ? AND kind = ?", (clinic["id"], kind)).fetchone()
    if not link:
        return []
    try:
        return [t[0] for t in stock.take(db, clinic, user["id"], link["stock_item_id"], link["quantity"], note=note)]
    except stock.StockError as exc:
        raise MalariaError(f"{STOCK_KINDS[kind]}: {exc}")


def put_back_move(db, clinic, user, move_id, note):
    from . import stock
    m = db.execute("SELECT * FROM stock_moves WHERE id = ? AND clinic_id = ?", (move_id, clinic["id"])).fetchone()
    try:
        stock.move(db, clinic, user["id"], m["item_id"], "adjust", -m["qty"], note=note, from_move_id=m["from_move_id"])
    except stock.StockError as exc:
        raise MalariaError(str(exc))


# ----------------------------------------------------------------------------------------------------------------------------- what to show
def for_patient(db, clinic, pid):
    rows = [dict(r) for r in db.execute("SELECT * FROM malaria_cases WHERE clinic_id = ? AND patient_id = ? ORDER BY seen_on DESC, id DESC",
                                        (clinic["id"], pid))]
    for r in rows:
        r["marks"] = [] if r["void_reason"] else marks_of(r)
    return rows


def recent(db, clinic, days=7, now=None):
    """Standing cases seen in the last `days` days (today included), newest first, with their marks."""
    cid, today = clinic["id"], _today(clinic, now)
    since = (today - timedelta(days=days - 1)).isoformat()
    rows = []
    for r in db.execute("""SELECT m.*, p.first_name, p.last_name FROM malaria_cases m JOIN patients p ON p.id = m.patient_id AND p.clinic_id = m.clinic_id
                           WHERE m.clinic_id = ? AND m.void_reason = '' AND m.seen_on >= ? AND p.anonymised_on IS NULL
                           ORDER BY m.seen_on DESC, m.id DESC""", (cid, since)).fetchall():
        rows.append({**dict(r), "name": f"{r['first_name']} {r['last_name']}", "marks": marks_of(r)})
    return {"rows": rows, "since": since}


def _pct(a, b):
    return round(100 * a / b) if b else None


def report(db, clinic, start, end):
    """The counts for the dates: suspected cases, tested, positive (and under 5), positivity, severe, referred, and each mark."""
    a, b = _date(start), _date(end)
    if b < a:
        raise MalariaError("The end date must not be before the start date.")
    if (b - a).days > 731:
        raise MalariaError("Pick at most two years.")
    rows = db.execute("SELECT * FROM malaria_cases WHERE clinic_id = ? AND void_reason = '' AND seen_on BETWEEN ? AND ?",
                      (clinic["id"], a.isoformat(), b.isoformat())).fetchall()
    tested = [r for r in rows if r["test"] != "none"]
    pos = [r for r in tested if r["result"] == "positive"]
    out = {"suspected": len(rows), "tested": len(tested), "rdt": sum(1 for r in tested if r["test"] == "rdt"),
           "microscopy": sum(1 for r in tested if r["test"] == "microscopy"), "positive": len(pos),
           "positive_under_5": sum(1 for r in pos if r["age_years"] is not None and r["age_years"] < UNDER_FIVE),
           "positive_pregnant": sum(1 for r in pos if r["pregnant"]),
           "severe": sum(1 for r in rows if r["severity"] == "severe"), "referred": sum(1 for r in rows if r["referred"]),
           "marks": {k: 0 for k in MARKS}}
    for r in rows:
        for m in marks_of(r):
            out["marks"][m] += 1
    out["tested_pct"] = _pct(len(tested), len(rows))
    out["positivity_pct"] = _pct(len(pos), len(tested))
    return out
