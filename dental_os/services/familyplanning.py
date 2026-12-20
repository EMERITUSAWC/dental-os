"""Family planning (version 0.123). A clinician records a family planning visit: whether the client is new to the clinic's family planning, continuing
or restarting, the method chosen or continued (or the method stopped, with a reason), how much was given when it is a supply, and the date to come
back. The clinic sees everyone whose return date has passed with no visit since, and the method mix for any dates.
The return date is the clinician's: no interval is built in, because it depends on the product and the person.
Audit entries say what happened and the method's code, never a quantity, a reason typed or a note."""
from datetime import timedelta

from . import audit, patients as P, permissions
from .maternity import STRIKE_REASONS, MaternityError, _date, _is_id, _note, _today, _whole

CLIENT_TYPES = {"new": "New to family planning here", "continuing": "Continuing", "restart": "Restarting after a gap"}
METHODS = {"pill_combined": "Combined pill", "pill_progestogen": "Progestogen-only pill", "injectable": "Injectable",
           "implant": "Implant", "patch": "Patch", "vaginal_ring": "Vaginal ring", "iud_copper": "Copper IUD", "iud_hormonal": "Hormonal IUD", "condom_male": "Male condoms",
           "condom_female": "Female condoms", "emergency": "Emergency contraception", "lam": "Breastfeeding method (LAM)",
           "fertility_awareness": "Fertility awareness", "withdrawal": "Withdrawal", "sterilisation_female": "Female sterilisation", "vasectomy": "Vasectomy"}
STOP_REASONS = {"side_effects": "Side effects", "wants_pregnancy": "Wants a pregnancy", "pregnant": "Pregnant", "switching": "Switching method",
                "other": "Other"}
MAX_QUANTITY = 1000


def record(db, clinic, user, pid, client_type, method, seen_on=None, quantity=None, return_on=None, stopped=False, stop_reason="", note="", now=None):
    """Record one family planning visit. Returns its id."""
    cid, today = clinic["id"], _today(clinic, now)
    person = P.get(db, cid, pid) if _is_id(pid) else None
    if not person:
        raise MaternityError("That person was not found.")
    if person["anonymised_on"]:
        raise MaternityError("That person has been anonymised.")
    day = today if seen_on in (None, "") else _date(seen_on)
    if day > today:
        raise MaternityError("The date cannot be in the future.")
    if client_type not in CLIENT_TYPES:
        raise MaternityError("Pick whether the client is new, continuing or restarting.")
    if method not in METHODS:
        raise MaternityError("Pick the method, from the list.")
    if not isinstance(stopped, bool):
        raise MaternityError("Say whether the method is being stopped.")
    if stopped:
        if stop_reason not in STOP_REASONS:
            raise MaternityError("Pick why the method is stopped, from the list.")
        if quantity is not None or return_on not in (None, ""):
            raise MaternityError("A stopped method has no supply and no return date.")
    elif stop_reason not in ("", None):
        raise MaternityError("A reason to stop is only for a method being stopped.")
    if quantity is not None and not _whole(quantity, 1, MAX_QUANTITY):
        raise MaternityError("Give the amount given as a whole number from 1 to 1000.")
    back = None if return_on in (None, "") else _date(return_on)
    if back is not None and not day < back <= day + timedelta(days=3653):
        raise MaternityError("The return date must be after the visit and within ten years.")
    text = _note(note, 300)
    vid = db.execute("""INSERT INTO fp_visits(clinic_id, patient_id, seen_on, client_type, method, stopped, stop_reason, quantity, return_on, note,
                        recorded_by) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                     (cid, pid, day.isoformat(), client_type, method, 1 if stopped else 0, stop_reason or "", quantity,
                      back.isoformat() if back else None, text, user["id"])).lastrowid
    link = db.execute("SELECT stock_item_id FROM fp_method_items WHERE clinic_id = ? AND method = ?", (cid, method)).fetchone()
    if link and quantity and not stopped:                     # 0.124: the supply is taken from stock
        from . import stock
        try:
            taken = stock.take(db, clinic, user["id"], link["stock_item_id"], quantity, note="Family planning")
        except stock.StockError as exc:
            raise MaternityError(str(exc))
        for move_id, _batch, _n in taken:
            db.execute("INSERT INTO fp_visit_moves(clinic_id, visit_id, move_id) VALUES (?,?,?)", (cid, vid, move_id))
    audit.log(db, cid, user["id"], "fp.stop" if stopped else "fp.visit", "fp_visit", vid, method)
    return vid


def strike(db, clinic, user, visit_id, reason, now=None, put_back=False):
    cid, today = clinic["id"], _today(clinic, now)
    row = db.execute("SELECT * FROM fp_visits WHERE id = ? AND clinic_id = ?", (visit_id, cid)).fetchone() if _is_id(visit_id) else None
    if not row:
        raise MaternityError("That visit was not found.")
    if row["void_reason"]:
        raise MaternityError("That visit is already struck out.")
    if row["recorded_by"] != user["id"] and not permissions.can_sign(user):
        raise MaternityError("Only the person who recorded it, a dentist or a manager can strike it out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise MaternityError("Pick why it is struck out, from the list.")
    n = db.execute("UPDATE fp_visits SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ? AND void_reason = ''",
                   (reason, today.isoformat(), user["id"], visit_id, cid)).rowcount
    if n != 1:
        raise MaternityError("That visit has just changed. Look at it again.")
    if not isinstance(put_back, bool):
        raise MaternityError("Say whether the supply goes back into stock.")
    if put_back:
        moves = db.execute("""SELECT m.* FROM fp_visit_moves v JOIN stock_moves m ON m.id = v.move_id AND m.clinic_id = v.clinic_id
                              WHERE v.clinic_id = ? AND v.visit_id = ? ORDER BY m.id""", (cid, visit_id)).fetchall()
        if not moves:
            raise MaternityError("This supply was not taken from stock, so nothing goes back.")
        from . import stock
        for m in moves:
            try:
                stock.move(db, clinic, user["id"], m["item_id"], "adjust", -m["qty"], note="Family planning visit struck out, not given",
                           from_move_id=m["from_move_id"])
            except stock.StockError as exc:
                raise MaternityError(str(exc))
    audit.log(db, cid, user["id"], "fp.strike", "fp_visit", visit_id, reason + (":back" if put_back else ""))


# ----------------------------------------------------------------------------------------------------------------------------- what to show
def for_patient(db, clinic, pid, now=None):
    """A person's visits, newest first, and the method in use: the latest standing visit's method unless that visit stopped it."""
    cid, today = clinic["id"], _today(clinic, now)
    visits = [dict(v) for v in db.execute("SELECT * FROM fp_visits WHERE clinic_id = ? AND patient_id = ? ORDER BY seen_on DESC, id DESC", (cid, pid))]
    kept = [v for v in visits if not v["void_reason"]]
    latest = kept[0] if kept else None
    current = latest if latest and not latest["stopped"] else None
    return {"visits": visits, "current": current,
            "overdue": bool(current and current["return_on"] and current["return_on"] < today.isoformat())}


def defaulters(db, clinic, now=None):
    """Everyone whose latest standing visit set a return date that has passed, the longest overdue first."""
    cid, today = clinic["id"], _today(clinic, now)
    rows = []
    for r in db.execute("""SELECT v.*, p.first_name, p.last_name FROM fp_visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                           WHERE v.clinic_id = ? AND v.void_reason = '' AND p.anonymised_on IS NULL
                           AND NOT EXISTS (SELECT 1 FROM fp_visits w WHERE w.clinic_id = v.clinic_id AND w.patient_id = v.patient_id AND w.void_reason = ''
                                           AND (w.seen_on > v.seen_on OR (w.seen_on = v.seen_on AND w.id > v.id)))""", (cid,)).fetchall():
        if r["stopped"] or not r["return_on"] or r["return_on"] >= today.isoformat():
            continue
        rows.append({**dict(r), "name": f"{r['first_name']} {r['last_name']}",
                     "days_late": (today - _date(r["return_on"])).days})
    rows.sort(key=lambda x: (-x["days_late"], x["name"], x["patient_id"]))
    return {"rows": rows, "today": today.isoformat()}


def method_mix(db, cid, start, end):
    """For the visits in the dates: per method, new clients, all clients seen (each person once per method) and stops."""
    a, b = start, end
    out = {}
    for m in METHODS:
        out[m] = {"new": 0, "clients": 0, "stops": 0}
    for r in db.execute("""SELECT method, client_type, stopped, patient_id FROM fp_visits WHERE clinic_id = ? AND void_reason = ''
                           AND seen_on BETWEEN ? AND ?""", (cid, a, b)).fetchall():
        o = out[r["method"]]
        if r["stopped"]:
            o["stops"] += 1
        elif r["client_type"] == "new":
            o["new"] += 1
    for r in db.execute("""SELECT method, COUNT(DISTINCT patient_id) AS n FROM fp_visits WHERE clinic_id = ? AND void_reason = '' AND stopped = 0
                           AND seen_on BETWEEN ? AND ? GROUP BY method""", (cid, a, b)).fetchall():
        out[r["method"]]["clients"] = r["n"]
    return {k: v for k, v in out.items() if v["new"] or v["clients"] or v["stops"]}


def method_items(db, cid):
    """Each method's linked stock item, by method."""
    return {r["method"]: dict(r) for r in db.execute("""SELECT f.method, f.stock_item_id, s.name FROM fp_method_items f
                                                        JOIN stock_items s ON s.id = f.stock_item_id AND s.clinic_id = f.clinic_id
                                                        WHERE f.clinic_id = ?""", (cid,)).fetchall()}


def link_stock(db, clinic, user, method, item_id):
    """A manager links a method to the stock item it is given from, or unlinks it (item_id None)."""
    from . import stock
    cid = clinic["id"]
    if user["role"] != "manager":
        raise MaternityError("Only a manager can link a method to stock.")
    if method not in METHODS:
        raise MaternityError("Pick the method, from the list.")
    if item_id is None:
        db.execute("DELETE FROM fp_method_items WHERE clinic_id = ? AND method = ?", (cid, method))
    else:
        item = stock.get_item(db, cid, item_id) if _is_id(item_id) else None
        if not item or not item["active"]:
            raise MaternityError("Pick a stock item that is in use.")
        if db.execute("SELECT 1 FROM fp_method_items WHERE clinic_id = ? AND method = ?", (cid, method)).fetchone():
            db.execute("UPDATE fp_method_items SET stock_item_id = ? WHERE clinic_id = ? AND method = ?", (item_id, cid, method))
        else:
            db.execute("INSERT INTO fp_method_items(clinic_id, method, stock_item_id) VALUES (?,?,?)", (cid, method, item_id))
    audit.log(db, cid, user["id"], "fp.stock_link", "clinic", cid, method + (":linked" if item_id else ":unlinked"))
