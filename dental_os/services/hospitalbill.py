"""Hospital billing by tariff group (version 0.94): one charge for a whole visit or a whole operation, priced from a list.

Payers that pay hospitals by diagnosis-related groups, Ghana's NHIS among them with its G-DRG list, set one price for a kind of visit or
operation rather than a price for each item. A clinic keeps those groups here: a code, a name, what the group applies to (an outpatient,
day case, inpatient or emergency visit, or a theatre case) and its own price. A payer's price for a group goes in that payer's price
list, as for any treatment, so estimates, claims, diagnoses (ICD-10, 0.52) and monthly batches all work unchanged.

No tariff is shipped with the code. The NHIA publishes its own list and changes it (a 50 per cent rise began in August 2026), and a
price typed from memory is how claims are lost. A clinic imports the list it has been given, as a CSV or Excel file, with a preview.

Charging. A finished visit, or a theatre case whose person has left the theatre, is charged with one group that applies to it. The
charge is finished work on the account ("done" on the day the visit ended or the person left theatre), so balances, invoices and
statements see it. A visit or a case has one live charge at a time; voiding the work (with a reason) lets it be charged again. A closed
accounting period refuses a charge dated inside it. The payer's attendance code for the visit (for example the code the NHIS gives to
show that the member attended) can be kept on the visit and goes on the batch CSV.

What is left to charge: finished visits, finished theatre cases and finished bed stays (0.82) without a live charge, for the whole clinic.
Audit entries say what happened and never carry words typed by anyone. No web framework here."""
import csv
import datetime
import io
import re

from . import audit, bedcharges, drg, ghclaims, insurance, migrate, periodlock, treatment
from .billing import _begin
from .money import parse_money
from .timeutil import now_local

APPLIES = {"outpatient": "Outpatient visit", "day_case": "Day case", "inpatient": "Inpatient stay", "emergency": "Emergency visit",
           "theatre": "Theatre case"}
CATEGORY = "Tariff group"
CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-_/]{0,19}$")
REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-/ ]{2,39}$")
IMPORT_COLUMNS = {"code": {"code", "g-drg", "gdrg", "g drg", "drg", "tariff code", "group code"},
                  "name": {"name", "description", "descript", "group", "group name", "service"},
                  "applies_to": {"applies to", "type", "kind", "visit type", "for"},
                  "price": {"price", "fee", "tariff", "tariff price", "amount", "rate"}}
OPTIONAL_COLUMNS = {"starts_on": {"starts on", "start", "start date", "starts", "effective from", "effective", "effective date", "from",
                                  "valid from"}}
DAY_CELL = re.compile(r"(\d{4}-\d{2}-\d{2})(?: \d{2}:\d{2}(?::\d{2})?)?")
APPLY_WORDS = {"outpatient": "outpatient", "opd": "outpatient", "out patient": "outpatient", "out-patient": "outpatient",
               "day case": "day_case", "day_case": "day_case", "daycase": "day_case", "inpatient": "inpatient", "ipd": "inpatient",
               "in patient": "inpatient", "in-patient": "inpatient", "admission": "inpatient", "emergency": "emergency", "a&e": "emergency",
               "theatre": "theatre", "surgery": "theatre", "operation": "theatre", "surgical": "theatre"}
MAX_ROWS = 5000


class HospitalBillError(ValueError):
    pass


# ------------------------------------------------------------------------------------------------------------ tariff groups
def groups(db, cid, applies_to=None, payer_id=None):
    """The clinic's tariff groups, with the payer's price when a payer is given."""
    sql = """SELECT t.id, t.applies_to, c.id AS code_id, c.code, c.name, c.fee_p, pf.fee_p AS payer_fee_p
             FROM tariff_groups t JOIN procedure_codes c ON c.id = t.code_id
             LEFT JOIN payer_fees pf ON pf.code_id = c.id AND pf.payer_id = ? AND pf.clinic_id = t.clinic_id
             WHERE t.clinic_id = ?"""
    args = [payer_id or 0, cid]
    if applies_to:
        sql += " AND t.applies_to = ?"
        args.append(applies_to)
    return db.execute(sql + " ORDER BY t.applies_to, c.code", args).fetchall()


def get_group(db, cid, code_id):
    return db.execute("""SELECT t.applies_to, c.* FROM tariff_groups t JOIN procedure_codes c ON c.id = t.code_id
                         WHERE t.clinic_id = ? AND c.id = ?""", (cid, code_id)).fetchone()


# ------------------------------------------------------------------------------------------------------------ dated prices (0.131)
FIRST_DAY, LAST_DAY = "2000-01-01", "2100-12-31"


def price_on(db, cid, code_id, day):
    """What a group costs on a day: the latest price that started on or before it, else the group's own price. None if there is no such
    group in the clinic."""
    base = db.execute("""SELECT c.fee_p FROM tariff_groups t JOIN procedure_codes c ON c.id = t.code_id
                         WHERE t.clinic_id = ? AND c.id = ?""", (cid, code_id)).fetchone()
    if not base:
        return None
    dated = db.execute("""SELECT fee_p FROM tariff_prices WHERE clinic_id = ? AND code_id = ? AND effective_from <= ?
                          ORDER BY effective_from DESC LIMIT 1""", (cid, code_id, str(day)[:10])).fetchone()
    return dated["fee_p"] if dated else base["fee_p"]


def prices(db, cid, code_id=None):
    """The dated prices, oldest first: one group's, or every group's with its code and name."""
    sql = """SELECT p.id, p.code_id, p.effective_from, p.fee_p, c.code, c.name FROM tariff_prices p JOIN procedure_codes c ON c.id = p.code_id
             WHERE p.clinic_id = ?"""
    args = [cid]
    if code_id is not None:
        sql += " AND p.code_id = ?"
        args.append(code_id)
    return db.execute(sql + " ORDER BY c.code, p.effective_from", args).fetchall()


def _day(value):
    text = value.strip() if isinstance(value, str) else ""
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            raise ValueError
        datetime.date.fromisoformat(text)
    except ValueError:
        raise HospitalBillError("Give the day the price starts, as year-month-day, for example 2026-08-01.")
    if not FIRST_DAY <= text <= LAST_DAY:
        raise HospitalBillError("Give the day the price starts, between 2000 and 2100.")
    return text


def _row_day(cell):
    """The start day typed on one row of a list: blank means none; Excel dates arrive as year-month-day, maybe with a time, which is dropped."""
    text = cell.strip() if isinstance(cell, str) else ""
    if not text:
        return None
    found = DAY_CELL.fullmatch(text)
    return _day(found.group(1) if found else text)


def schedule_price(db, clinic, user_id, code_id, price, effective_from):
    """Give a group a price that starts on a day. The same day again changes that price. Charges already made never change."""
    cid = clinic["id"]
    _begin(db)
    if not get_group(db, cid, code_id if isinstance(code_id, int) else -1):
        raise HospitalBillError("Pick a tariff group from the list.")
    day = _day(effective_from)
    fee = _price(price, clinic)
    price_id, outcome = _put_price(db, cid, user_id, code_id, day, fee)
    audit.log(db, cid, user_id, "tariff.price", "procedure_code", code_id, outcome)
    return price_id


def _put_price(db, cid, user_id, code_id, day, fee):
    """Write one dated price: a new one, or a change to the one on the same day. Returns (id, 'new' or 'changed')."""
    row = db.execute("SELECT id FROM tariff_prices WHERE code_id = ? AND effective_from = ?", (code_id, day)).fetchone()
    if row:
        db.execute("UPDATE tariff_prices SET fee_p = ?, created_by = ? WHERE id = ?", (fee, user_id, row["id"]))
        return row["id"], "changed"
    return db.execute("INSERT INTO tariff_prices(clinic_id, code_id, effective_from, fee_p, created_by) VALUES (?,?,?,?,?)",
                      (cid, code_id, day, fee, user_id)).lastrowid, "new"


def remove_price(db, clinic, user_id, price_id):
    cid = clinic["id"]
    _begin(db)
    row = db.execute("SELECT id, code_id FROM tariff_prices WHERE id = ? AND clinic_id = ?", (price_id, cid)).fetchone()
    if not row:
        raise HospitalBillError("That price was not found.")
    db.execute("DELETE FROM tariff_prices WHERE id = ?", (row["id"],))
    audit.log(db, cid, user_id, "tariff.price_remove", "procedure_code", row["code_id"])


# ------------------------------------------------------------------------------------------------------------ dated payer prices (0.134)
def payer_price_on(db, cid, payer_id, code_id, day):
    """What a payer pays for a group on a day: the latest dated price that started on or before it, else the payer's single price.
    None when the payer has no price for the group on that day (the clinic's own price is then used by estimates and claims)."""
    return insurance.payer_fee_on(db, cid, payer_id, code_id, str(day)[:10])


def payer_prices(db, cid, payer_id):
    """One payer's dated prices, with each group's code and name, in code and day order."""
    return list(db.execute("""SELECT f.id, f.code_id, f.effective_from, f.fee_p, c.code, c.name FROM payer_fee_changes f
                              JOIN procedure_codes c ON c.id = f.code_id WHERE f.clinic_id = ? AND f.payer_id = ?
                              ORDER BY c.code, f.effective_from""", (cid, payer_id)).fetchall())


def _put_payer_price(db, cid, user_id, payer_id, code_id, day, fee):
    """Write one dated payer price: a new one, or a change to the one on the same day. Returns (id, 'new' or 'changed')."""
    row = db.execute("SELECT id FROM payer_fee_changes WHERE payer_id = ? AND code_id = ? AND effective_from = ?", (payer_id, code_id, day)).fetchone()
    if row:
        db.execute("UPDATE payer_fee_changes SET fee_p = ?, created_by = ? WHERE id = ?", (fee, user_id, row["id"]))
        return row["id"], "changed"
    return db.execute("""INSERT INTO payer_fee_changes(clinic_id, payer_id, code_id, effective_from, fee_p, created_by) VALUES (?,?,?,?,?,?)""",
                      (cid, payer_id, code_id, day, fee, user_id)).lastrowid, "new"


def schedule_payer_price(db, clinic, user_id, payer_id, code_id, price, effective_from):
    """Give a payer a price for a group that starts on a day. The same day again changes that price. Charges and claims already made never
    change."""
    cid = clinic["id"]
    _begin(db)
    payer = _payer(db, cid, payer_id if isinstance(payer_id, int) else None)
    if not payer:
        raise HospitalBillError("Pick a payer from the list.")
    if not get_group(db, cid, code_id if isinstance(code_id, int) else -1):
        raise HospitalBillError("Pick a tariff group from the list.")
    day = _day(effective_from)
    fee = _price(price, clinic)
    change_id, outcome = _put_payer_price(db, cid, user_id, payer, code_id, day, fee)
    audit.log(db, cid, user_id, "tariff.payer_price", "payer", payer, outcome)
    return change_id


def remove_payer_price(db, clinic, user_id, change_id):
    cid = clinic["id"]
    _begin(db)
    row = db.execute("SELECT id, payer_id FROM payer_fee_changes WHERE id = ? AND clinic_id = ?", (change_id, cid)).fetchone() if isinstance(change_id, int) else None
    if not row:
        raise HospitalBillError("That price was not found.")
    db.execute("DELETE FROM payer_fee_changes WHERE id = ?", (row["id"],))
    audit.log(db, cid, user_id, "tariff.payer_price_remove", "payer", row["payer_id"])


def _applies(value):
    v = re.sub(r"\s+", " ", str(value or "").strip().lower())
    if v in APPLIES:
        return v
    if v in APPLY_WORDS:
        return APPLY_WORDS[v]
    raise HospitalBillError("Say what the group is for: outpatient, day case, inpatient, emergency or theatre.")


def _code_text(value):
    code = str(value or "").strip().upper()
    if not CODE_RE.match(code):
        raise HospitalBillError("A group code is 1 to 20 letters, numbers, dots, dashes or slashes.")
    return code


def _name_text(value):
    name = re.sub(r"\s+", " ", str(value or "").strip())
    if not name:
        raise HospitalBillError("Give the group a name.")
    if len(name) > 120:
        raise HospitalBillError("A group name can be at most 120 characters.")
    return name


def _price(text, clinic):
    try:
        return parse_money(str(text or ""), clinic["currency"], allow_zero=True)
    except ValueError as exc:
        raise HospitalBillError(str(exc))


def _payer(db, cid, payer_id):
    if payer_id in (None, "", 0):
        return None
    row = db.execute("SELECT id FROM payers WHERE id = ? AND clinic_id = ?", (payer_id, cid)).fetchone()
    if not row:
        raise HospitalBillError("That payer was not found.")
    return row["id"]


def _save(db, clinic, code, name, applies_to, price, payer_id, starts_on=None, user_id=None):
    """Create or update one group. Returns (outcome, code id, dated). The price is the clinic's own, or the payer's when a payer is given.
    With a start day, a group already here gets a dated price, the clinic's or the payer's, and keeps its earlier price for earlier days
    (dated is then True); a new group has no earlier price, so it takes the price straight away."""
    cid = clinic["id"]
    row = db.execute("SELECT c.id, t.id AS tid FROM procedure_codes c LEFT JOIN tariff_groups t ON t.code_id = c.id WHERE c.clinic_id = ? AND c.code = ?",
                     (cid, code)).fetchone()
    if row and not row["tid"]:
        raise HospitalBillError("That code is already used for a treatment. Give the group another code.")
    if row:
        code_id, outcome = row["id"], "changed"
        db.execute("UPDATE procedure_codes SET name = ? WHERE id = ?", (name, code_id))
        db.execute("UPDATE tariff_groups SET applies_to = ? WHERE code_id = ?", (applies_to, code_id))
    else:
        code_id, outcome = db.execute("""INSERT INTO procedure_codes(clinic_id, code, name, category, fee_p, active) VALUES (?,?,?,?,?,0)""",
                                      (cid, code, name, CATEGORY, 0 if payer_id else price)).lastrowid, "new"
        db.execute("INSERT INTO tariff_groups(clinic_id, code_id, applies_to) VALUES (?,?,?)", (cid, code_id, applies_to))
    dated = False
    if payer_id and starts_on and outcome == "changed":
        _put_payer_price(db, cid, user_id, payer_id, code_id, starts_on, price)
        dated = True
    elif payer_id:
        db.execute("""INSERT INTO payer_fees(clinic_id, payer_id, code_id, fee_p) VALUES (?,?,?,?)
                      ON CONFLICT(payer_id, code_id) DO UPDATE SET fee_p = excluded.fee_p""", (cid, payer_id, code_id, price))
    elif starts_on and outcome == "changed":
        _put_price(db, cid, user_id, code_id, starts_on, price)
        dated = True
    else:
        db.execute("UPDATE procedure_codes SET fee_p = ? WHERE id = ?", (price, code_id))
    return outcome, code_id, dated


def save_group(db, clinic, user_id, code, name, applies_to, price, payer_id=None):
    payer_id = _payer(db, clinic["id"], payer_id)
    outcome, code_id, _ = _save(db, clinic, _code_text(code), _name_text(name), _applies(applies_to), _price(price, clinic), payer_id)
    audit.log(db, clinic["id"], user_id, "tariff.save", "procedure_code", code_id, outcome)
    return code_id


def _columns(header):
    found = {}
    for i, h in enumerate(header):
        n = re.sub(r"[_\s]+", " ", (h or "").replace("﻿", "").strip().lower())
        for field, names in (*IMPORT_COLUMNS.items(), *OPTIONAL_COLUMNS.items()):
            if field not in found and n in names:
                found[field] = i
    return found


def import_list(db, clinic, user_id, file_name, data, payer_id=None, keep=False, starts_on=None):
    """Bring a tariff list in from a CSV or Excel file. Without keep, everything is undone at the end, so the result is a true preview.
    With starts_on (0.133), the prices on the list start on that day: each group already here gets a dated price, and a new group takes its
    price straight away. With a payer (0.134) the dated price is that payer's own; the payer's single price stays for earlier days.
    A list may also carry an optional starts on column (0.150): a row's own day beats the day given for the file, a blank cell uses the day
    given for the file, and with neither the price changes at once. "row_days" counts the rows that had a day of their own.
    Returns {"new", "changed", "dated", "row_days", "rows", "problems": [{"file", "line", "text"}], "starts_on"}. The file itself is not kept."""
    cid = clinic["id"]
    payer_id = _payer(db, cid, payer_id)
    starts_on = starts_on.strip() if isinstance(starts_on, str) else starts_on
    if starts_on:
        starts_on = _day(starts_on)
    else:
        starts_on = None
    try:
        files = migrate.files_in(file_name, data)
    except migrate.MigrateError as exc:
        raise HospitalBillError(str(exc))
    usable = [(name, header, rows, _columns(header)) for name, header, rows in files]
    usable = [u for u in usable if {"code", "name", "applies_to", "price"} <= set(u[3])]
    if not usable:
        raise HospitalBillError("No sheet or file has the four columns needed: code, name, applies to and price.")
    if sum(len(u[2]) for u in usable) > MAX_ROWS:
        raise HospitalBillError("That list has more than 5,000 rows. Split it into smaller files.")
    _begin(db)
    out = {"new": 0, "changed": 0, "dated": 0, "row_days": 0, "rows": 0, "problems": [], "starts_on": starts_on}
    seen = set()
    try:
        for name, header, rows, cols in usable:
            for line, cells in enumerate(rows, start=2):
                if not any((c or "").strip() for c in cells):
                    continue
                out["rows"] += 1
                get = lambda f: cells[cols[f]] if cols[f] < len(cells) else ""          # noqa: E731
                try:
                    code = _code_text(get("code"))
                    if code in seen:
                        raise HospitalBillError("This code is on the list twice. Only the first is used.")
                    seen.add(code)
                    own = _row_day(cells[cols["starts_on"]]) if cols.get("starts_on", len(cells)) < len(cells) else None
                    outcome, _, dated = _save(db, clinic, code, _name_text(get("name")), _applies(get("applies_to")), _price(get("price"), clinic),
                                              payer_id, own or starts_on, user_id)
                    out[outcome] += 1
                    out["dated"] += dated
                    out["row_days"] += bool(own)
                except HospitalBillError as exc:
                    out["problems"].append({"file": name, "line": line, "text": str(exc)})
    except Exception:
        db.rollback()
        raise
    if keep:
        audit.log(db, cid, user_id, "tariff.import", "payer" if payer_id else None, payer_id,
                  f"{out['new']} new, {out['changed']} changed, {len(out['problems'])} not read" + (f", starts {starts_on}" if starts_on else "")
                  + (f", {out['row_days']} with their own day" if out["row_days"] else ""))
        db.commit()
    else:
        db.rollback()
    return out


def export_day(value, today):
    """The day a download is for: today when none is given, else a real calendar day as year-month-day."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return today
    try:
        return _day(value)
    except HospitalBillError:
        raise HospitalBillError("Give the day as year-month-day, for example 2026-08-01, between 2000 and 2100.")


def export_csv(db, clinic, payer_id=None, day=None):
    """The clinic's groups as a CSV in the same layout the import reads, so a list can be checked, edited and brought back. Since 0.136 the
    price is the one in force on the day (today when none is given): the clinic's dated price, or with a payer the payer's dated price,
    then the payer's single price, then the clinic's own price for that day. This is the same price a charge or a claim would use."""
    from .dataio import _safe_cell
    from .money import plain
    from . import insurance
    cid = clinic["id"]
    day = export_day(day, now_local(clinic["timezone"]).date().isoformat())
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["code", "name", "applies to", "price"])
    for g in groups(db, cid):
        fee = price_on(db, cid, g["code_id"], day)
        if payer_id:
            fee = insurance.allowed_fee(db, cid, payer_id, g["code_id"], fee, day)
        w.writerow([_safe_cell(g["code"]), _safe_cell(g["name"]), g["applies_to"], plain(fee, clinic["currency"])])
    return buf.getvalue()


# ----------------------------------------------------------------------------------------------------------------- charging
def _live(db, table, column, row_id):
    return db.execute(f"""SELECT c.id FROM {table} c JOIN procedures p ON p.id = c.procedure_id
                          WHERE c.{column} = ? AND p.status = 'done'""", (row_id,)).fetchone()


def _charge(db, clinic, user_id, patient_id, code_id, day, dx):
    cid = clinic["id"]
    periodlock.check(db, clinic, day, HospitalBillError)
    fee = price_on(db, cid, code_id, day)
    pid = db.execute("""INSERT INTO procedures(clinic_id, patient_id, code_id, status, fee_p, planned_on, done_on, created_by)
                        VALUES (?,?,?,'done',?,?,?,?)""", (cid, patient_id, code_id, fee, day, day, user_id)).lastrowid
    if dx:
        try:
            ghclaims.set_dx(db, clinic, user_id, pid, dx)
        except ghclaims.ClaimFormError as exc:
            raise HospitalBillError(str(exc))
    return pid, fee


def _group_for(db, cid, code_id, applies_to):
    try:
        code_id = int(code_id)
    except (TypeError, ValueError):
        raise HospitalBillError("Pick a tariff group.")
    g = get_group(db, cid, code_id)
    if not g:
        raise HospitalBillError("Pick a tariff group from the list.")
    if g["applies_to"] != applies_to:
        raise HospitalBillError("That group does not apply to this kind of visit or case. Pick one from the list for it.")
    return code_id


def charge_visit(db, clinic, user_id, vid, code_id, dx=None):
    """Charge a finished visit with one tariff group that applies to its type. Returns the id of the work it created."""
    cid = clinic["id"]
    _begin(db)
    v = db.execute("SELECT * FROM visits WHERE id = ? AND clinic_id = ?", (vid, cid)).fetchone()
    if not v:
        raise HospitalBillError("That visit was not found.")
    if v["status"] != "finished" or not v["ended_at"]:
        raise HospitalBillError("Only a finished visit can be charged.")
    code_id = _group_for(db, cid, code_id, v["visit_type"])
    if _live(db, "visit_charges", "visit_id", v["id"]):
        raise HospitalBillError("That visit is already charged.")
    day = v["ended_at"][:10]
    pid, amount = _charge(db, clinic, user_id, v["patient_id"], code_id, day, dx)
    db.execute("INSERT INTO visit_charges(clinic_id, visit_id, procedure_id, code_id, amount_p, created_by) VALUES (?,?,?,?,?,?)",
               (cid, v["id"], pid, code_id, amount, user_id))
    audit.log(db, cid, user_id, "visit.charge", "visit", v["id"])
    return pid


def charge_case(db, clinic, user_id, case_id, code_id, dx=None):
    """Charge a theatre case whose person has left the theatre, with one theatre group."""
    cid = clinic["id"]
    _begin(db)
    c = db.execute("SELECT * FROM theatre_cases WHERE id = ? AND clinic_id = ?", (case_id, cid)).fetchone()
    if not c:
        raise HospitalBillError("That theatre case was not found.")
    if c["status"] != "done" or not c["patient_out_at"]:
        raise HospitalBillError("Charge a theatre case once the person has left the theatre.")
    code_id = _group_for(db, cid, code_id, "theatre")
    if _live(db, "theatre_case_charges", "case_id", c["id"]):
        raise HospitalBillError("That theatre case is already charged.")
    day = c["patient_out_at"][:10]
    pid, amount = _charge(db, clinic, user_id, c["patient_id"], code_id, day, dx)
    db.execute("INSERT INTO theatre_case_charges(clinic_id, case_id, procedure_id, code_id, amount_p, created_by) VALUES (?,?,?,?,?,?)",
               (cid, c["id"], pid, code_id, amount, user_id))
    audit.log(db, cid, user_id, "theatre.charge", "theatre_case", c["id"])
    return pid


TABLES = {"visit": ("visit_charges", "visit_id", "visit.charge_void", "visit"),
          "case": ("theatre_case_charges", "case_id", "theatre.charge_void", "theatre_case")}


def get_charge(db, cid, kind, charge_id):
    if kind not in TABLES:
        return None
    table = TABLES[kind][0]
    return db.execute(f"""SELECT c.*, p.status AS work_status, p.patient_id FROM {table} c JOIN procedures p ON p.id = c.procedure_id
                          WHERE c.id = ? AND c.clinic_id = ?""", (charge_id, cid)).fetchone()


def void_charge(db, clinic, user_id, kind, charge_id, reason):
    cid = clinic["id"]
    row = get_charge(db, cid, kind, charge_id)
    if not row:
        raise HospitalBillError("That charge was not found.")
    reason = reason.strip() if isinstance(reason, str) else ""
    if len(reason) < 3:
        raise HospitalBillError("Say why the charge is being voided.")
    if row["work_status"] != "done":
        raise HospitalBillError("That charge is already voided.")
    try:
        treatment.void(db, cid, user_id, row["procedure_id"], reason)
    except treatment.TreatmentError as exc:
        raise HospitalBillError(str(exc))
    table, column, action, object_type = TABLES[kind]
    audit.log(db, cid, user_id, action, object_type, row[column])


def set_payer_ref(db, clinic, user_id, vid, ref):
    """The payer's attendance code for a visit (for example the NHIS code that shows the member attended). Blank clears it."""
    cid = clinic["id"]
    v = db.execute("SELECT id FROM visits WHERE id = ? AND clinic_id = ?", (vid, cid)).fetchone()
    if not v:
        raise HospitalBillError("That visit was not found.")
    ref = re.sub(r"\s+", " ", ref.strip()) if isinstance(ref, str) else ""
    if ref and not REF_RE.match(ref):
        raise HospitalBillError("An attendance code is 3 to 40 letters, numbers, dashes, slashes or spaces.")
    db.execute("UPDATE visits SET payer_ref = ?, updated_at = datetime('now') WHERE id = ?", (ref, vid))
    audit.log(db, cid, user_id, "visit.payer_ref", "visit", vid, "set" if ref else "cleared")


# ---------------------------------------------------------------------------------------------------------- what is left
def for_patient(db, clinic, patient_id):
    """Finished visits and theatre cases, each with its live charge if there is one, newest first, and every charge made."""
    cid = clinic["id"]
    visits = db.execute(
        """SELECT v.id, v.visit_type, v.arrived_at, v.ended_at, v.payer_ref,
                  (SELECT c.id FROM visit_charges c JOIN procedures p ON p.id = c.procedure_id WHERE c.visit_id = v.id AND p.status = 'done') AS charge_id
           FROM visits v WHERE v.clinic_id = ? AND v.patient_id = ? AND v.status = 'finished' ORDER BY v.ended_at DESC, v.id DESC""",
        (cid, patient_id)).fetchall()
    cases = db.execute(
        """SELECT t.id, t.procedure_name, t.patient_out_at, th.name AS theatre,
                  (SELECT c.id FROM theatre_case_charges c JOIN procedures p ON p.id = c.procedure_id WHERE c.case_id = t.id AND p.status = 'done') AS charge_id
           FROM theatre_cases t JOIN theatres th ON th.id = t.theatre_id
           WHERE t.clinic_id = ? AND t.patient_id = ? AND t.status = 'done' ORDER BY t.patient_out_at DESC, t.id DESC""",
        (cid, patient_id)).fetchall()
    made = db.execute(
        """SELECT 'visit' AS kind, c.id, c.amount_p, c.created_at, pc.code, pc.name, p.status AS work_status, p.done_on, p.dx_code
           FROM visit_charges c JOIN procedures p ON p.id = c.procedure_id JOIN procedure_codes pc ON pc.id = c.code_id
           WHERE c.clinic_id = ? AND p.patient_id = ?
           UNION ALL
           SELECT 'case' AS kind, c.id, c.amount_p, c.created_at, pc.code, pc.name, p.status AS work_status, p.done_on, p.dx_code
           FROM theatre_case_charges c JOIN procedures p ON p.id = c.procedure_id JOIN procedure_codes pc ON pc.id = c.code_id
           WHERE c.clinic_id = ? AND p.patient_id = ?
           ORDER BY 4 DESC, 2 DESC""", (cid, patient_id, cid, patient_id)).fetchall()
    return {"visits": visits, "cases": cases, "made": made}


def unbilled(db, clinic, limit=500):
    """Across the clinic: finished visits, finished theatre cases and finished bed stays with no live charge, oldest first."""
    cid = clinic["id"]
    visits = db.execute(
        """SELECT v.id, v.patient_id, v.visit_type, v.ended_at, pa.first_name, pa.last_name FROM visits v JOIN patients pa ON pa.id = v.patient_id
           WHERE v.clinic_id = ? AND v.status = 'finished' AND NOT EXISTS (
             SELECT 1 FROM visit_charges c JOIN procedures p ON p.id = c.procedure_id WHERE c.visit_id = v.id AND p.status = 'done')
           ORDER BY v.ended_at, v.id LIMIT ?""", (cid, limit)).fetchall()
    cases = db.execute(
        """SELECT t.id, t.patient_id, t.patient_out_at, pa.first_name, pa.last_name FROM theatre_cases t JOIN patients pa ON pa.id = t.patient_id
           WHERE t.clinic_id = ? AND t.status = 'done' AND NOT EXISTS (
             SELECT 1 FROM theatre_case_charges c JOIN procedures p ON p.id = c.procedure_id WHERE c.case_id = t.id AND p.status = 'done')
           ORDER BY t.patient_out_at, t.id LIMIT ?""", (cid, limit)).fetchall()
    stays = db.execute(
        """SELECT s.id, v.patient_id, s.ended_at, pa.first_name, pa.last_name FROM bed_stays s JOIN visits v ON v.id = s.visit_id
           JOIN patients pa ON pa.id = v.patient_id
           WHERE s.clinic_id = ? AND s.ended_at IS NOT NULL AND NOT EXISTS (
             SELECT 1 FROM bed_stay_charges c JOIN procedures p ON p.id = c.procedure_id WHERE c.bed_stay_id = s.id AND p.status = 'done')
           ORDER BY s.ended_at, s.id LIMIT ?""", (cid, limit)).fetchall()
    return {"visits": visits, "cases": cases, "stays": stays}


# ------------------------------------------------------------------------------------------------------------ charge what is clear (0.135)
NO_RULE = "No diagnosis rule points to a group for this one."
SEVERAL = "More than one group fits. Choose one on the person's page."
MAX_CLEAR = 1000


def _limit(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_CLEAR:
        raise HospitalBillError(f"Give a number from 1 to {MAX_CLEAR}.")
    return value


def _clear_group(groups):
    """From the suggestions, the one group that is clear and the diagnosis to charge it with, or (None, why). A group is clear only when a
    diagnosis rule points to it, exactly one group is pointed to, and the choice is not just what was charged before."""
    ruled = [x for x in groups if x["rule_for"] or x["category_for"]]
    if not ruled:
        return None, NO_RULE
    if len(ruled) > 1:
        return None, SEVERAL
    return ruled[0], (ruled[0]["rule_for"] or ruled[0]["category_for"])[0]


def _try(db, out, kind, row, work):
    """Do one charge on its own savepoint. A refusal undoes just that item and says why; nothing it half-wrote stays."""
    db.execute("SAVEPOINT charge_clear_one")
    who = {"kind": kind, "id": row["id"], "patient_id": row["patient_id"], "name": f"{row['first_name']} {row['last_name']}"}
    try:
        got = work()
    except (HospitalBillError, bedcharges.BedChargeError) as exc:
        db.execute("ROLLBACK TO SAVEPOINT charge_clear_one")
        db.execute("RELEASE SAVEPOINT charge_clear_one")
        out["left"].append({**who, "why": str(exc)})
        return
    db.execute("RELEASE SAVEPOINT charge_clear_one")
    out["charged"].append({**who, **got})


def charge_clear(db, clinic, user_id, keep=False, limit=200):
    """Charge, in one go, the finished work that has one clear answer: a visit or a theatre case where exactly one tariff group is pointed to by
    the clinic's diagnosis rules (charged with that group and the person's own diagnosis), and a bed stay whose ward has a rate. The rest is
    listed with the reason. Without keep nothing is saved, so the result is a true preview. Oldest first, at most `limit` of each kind.
    Returns {"charged": [...], "left": [...], "kept": bool, "more": bool}. Each charged item has kind, id, patient_id, name, code, dx, amount_p."""
    limit = _limit(limit)
    cid = clinic["id"]
    _begin(db)
    todo = unbilled(db, clinic, limit + 1)
    out = {"charged": [], "left": [], "kept": bool(keep), "more": any(len(rows) > limit for rows in todo.values())}
    try:
        for v in todo["visits"][:limit]:
            visit = db.execute("SELECT * FROM visits WHERE id = ?", (v["id"],)).fetchone()
            group, dx = _clear_group(drg.for_visit(db, cid, v["patient_id"], visit)["groups"])
            if not group:
                out["left"].append({"kind": "visit", "id": v["id"], "patient_id": v["patient_id"], "name": f"{v['first_name']} {v['last_name']}", "why": dx})
                continue
            _try(db, out, "visit", v, lambda v=v, group=group, dx=dx: _done(db, "visit_charges", charge_visit(db, clinic, user_id, v["id"], group["code_id"], dx), group, dx))
        for c in todo["cases"][:limit]:
            group, dx = _clear_group(drg.for_case(db, cid, c["patient_id"], c)["groups"])
            if not group:
                out["left"].append({"kind": "case", "id": c["id"], "patient_id": c["patient_id"], "name": f"{c['first_name']} {c['last_name']}", "why": dx})
                continue
            _try(db, out, "case", c, lambda c=c, group=group, dx=dx: _done(db, "theatre_case_charges", charge_case(db, clinic, user_id, c["id"], group["code_id"], dx), group, dx))
        for s in todo["stays"][:limit]:
            _try(db, out, "stay", s, lambda s=s: _done(db, "bed_stay_charges", bedcharges.charge(db, clinic, user_id, s["id"]), None, None))
    except Exception:
        db.rollback()
        raise
    if keep:
        audit.log(db, cid, user_id, "hospital.charge_clear", None, None, f"{len(out['charged'])} charged, {len(out['left'])} left")
        db.commit()
    else:
        db.rollback()
    return out


def _done(db, table, proc_id, group, dx):
    amount = db.execute(f"SELECT SUM(amount_p) FROM {table} WHERE procedure_id = ?", (proc_id,)).fetchone()[0]     # 0.224: a split bed charge has a line per rate
    return {"code": group["code"] if group else None, "dx": dx, "amount_p": amount}
