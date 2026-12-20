"""Immunisations (version 0.117). A manager keeps the clinic's schedule: each dose of each vaccine (for example "Pentavalent", "dose 2") and the age
in days it is due at. Nothing is shipped, because national schedules differ by country and change; a clinic enters the one it follows, or imports it
from a file. A clinician records a dose given: the day, the batch and where it was given. A wrong record is struck out and kept.

For each person with a date of birth, every dose in use is due on the date of birth plus its age. A dose is given when a record of it stands, due
when its date has come and it is not given, and to come otherwise. The clinic's list shows everyone with a dose that is due, longest due first, up to
a chosen age. This is a record and a prompt: whether to give a dose is the clinician's decision.
Audit entries say what happened, never a batch number or a date."""
import csv
import io
from datetime import date, timedelta

from . import audit, patients as P, permissions
from .timeutil import now_local

SITES = {"left_arm": "Left arm", "right_arm": "Right arm", "left_thigh": "Left thigh", "right_thigh": "Right thigh", "oral": "By mouth", "other": "Other"}
STRIKE_REASONS = {"wrong_person": "Wrong person", "wrong_value": "Wrong value", "duplicate": "Duplicate", "other": "Other"}
UNITS = {"days": 1, "weeks": 7, "months": None, "years": None}
DATE_HELP = "Give the date as 2026-12-31."
MAX_IMPORT_ROWS = 200


class ImmuniseError(Exception):
    pass


def _today(clinic, now):
    return (now or now_local(clinic["timezone"])).date()


def _is_id(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _date(text):
    try:
        d = date.fromisoformat(text) if isinstance(text, str) else None
    except ValueError:
        d = None
    if d is None or d.isoformat() != text:
        raise ImmuniseError(DATE_HELP)
    return d


def age_days(amount, unit):
    """An age typed as a number and a unit, in days. A month counts as 30 days and a year as 365, so "9 months" is day 270."""
    if not _is_id(amount) or amount < 0:
        raise ImmuniseError("Give the age as a whole number of days, weeks, months or years.")
    if unit not in UNITS:
        raise ImmuniseError("Give the age as a whole number of days, weeks, months or years.")
    days = amount * {"days": 1, "weeks": 7, "months": 30, "years": 365}[unit]
    if days > 36500:
        raise ImmuniseError("Give the age as a whole number of days, weeks, months or years.")
    return days


def age_text(days):
    if days == 0:
        return "at birth"
    if days % 365 == 0:
        return f"{days // 365} y"
    if days % 30 == 0 and days < 730:
        return f"{days // 30} m"
    if days % 7 == 0:
        return f"{days // 7} wk"
    return f"{days} d"


# ----------------------------------------------------------------------------------------------------------------------------- the schedule
def doses(db, cid, active_only=False):
    return db.execute("SELECT * FROM vaccine_doses WHERE clinic_id = ?" + (" AND active = 1" if active_only else "") +
                      " ORDER BY due_age_days, lower(vaccine), lower(dose_label), id", (cid,)).fetchall()


def save_dose(db, clinic, user, dose_id, vaccine, dose_label, due_age, active=True):
    """A manager adds a dose to the schedule (dose_id None) or changes one. `due_age` is in days. Returns its id."""
    cid = clinic["id"]
    if user["role"] != "manager":
        raise ImmuniseError("Only a manager can change the immunisation schedule.")
    vaccine = vaccine.strip() if isinstance(vaccine, str) else ""
    if not 1 <= len(vaccine) <= 60:
        raise ImmuniseError("Give the vaccine's name, up to 60 characters.")
    dose_label = dose_label.strip() if isinstance(dose_label, str) else ""
    if not 1 <= len(dose_label) <= 30:
        raise ImmuniseError("Give the dose, for example dose 1, up to 30 characters.")
    if not _is_id(due_age) or not 0 <= due_age <= 36500:
        raise ImmuniseError("Give the age as a whole number of days, weeks, months or years.")
    if dose_id is not None and not db.execute("SELECT 1 FROM vaccine_doses WHERE id = ? AND clinic_id = ?", (dose_id, cid)).fetchone():
        raise ImmuniseError("That dose was not found.")
    same = db.execute("SELECT id FROM vaccine_doses WHERE clinic_id = ? AND lower(vaccine) = lower(?) AND lower(dose_label) = lower(?)",
                      (cid, vaccine, dose_label)).fetchone()
    if same and same["id"] != dose_id:
        raise ImmuniseError("That vaccine already has that dose in the schedule.")
    if dose_id is None:
        dose_id = db.execute("INSERT INTO vaccine_doses(clinic_id, vaccine, dose_label, due_age_days, active) VALUES (?,?,?,?,?)",
                             (cid, vaccine, dose_label, due_age, 1 if active else 0)).lastrowid
    else:
        db.execute("UPDATE vaccine_doses SET vaccine = ?, dose_label = ?, due_age_days = ?, active = ? WHERE id = ? AND clinic_id = ?",
                   (vaccine, dose_label, due_age, 1 if active else 0, dose_id, cid))
    audit.log(db, cid, user["id"], "immunise.schedule", "vaccine_dose", dose_id)
    return dose_id


def import_schedule(db, clinic, user, text, save=False):
    """Read a schedule from CSV text with three columns: vaccine, dose, age (such as "6 weeks", "9 months", "birth"). Returns what was read and every
    row that could not be read, by line. Saves only when `save` is true and every row was read."""
    if user["role"] != "manager":
        raise ImmuniseError("Only a manager can change the immunisation schedule.")
    rows, problems = [], []
    reader = csv.reader(io.StringIO(text or ""))
    for n, row in enumerate(reader, 1):
        cells = [c.strip() for c in row]
        if not any(cells):
            continue
        if n == 1 and cells and cells[0].lower() in ("vaccine", "name"):
            continue
        if len(cells) < 3:
            problems.append((n, "Each line needs the vaccine, the dose and the age."))
            continue
        vaccine, dose_label, age = cells[:3]
        words = age.lower().split()
        try:
            if words in (["birth"], ["at", "birth"]):
                days = 0
            elif len(words) == 2 and words[0].isdigit():
                unit = words[1] if words[1].endswith("s") else words[1] + "s"
                days = age_days(int(words[0]), unit)
            else:
                raise ImmuniseError("x")
        except ImmuniseError:
            problems.append((n, "Give the age as a number and days, weeks, months or years, or birth."))
            continue
        if not 1 <= len(vaccine) <= 60 or not 1 <= len(dose_label) <= 30:
            problems.append((n, "The vaccine's name or the dose is empty or too long."))
            continue
        rows.append((vaccine, dose_label, days))
    if len(rows) > MAX_IMPORT_ROWS:
        problems.append((0, "A file can hold up to 200 doses."))
    if save:
        if problems or not rows:
            raise ImmuniseError("Fix every line the check lists before importing.")
        for vaccine, dose_label, days in rows:
            same = db.execute("SELECT id FROM vaccine_doses WHERE clinic_id = ? AND lower(vaccine) = lower(?) AND lower(dose_label) = lower(?)",
                              (clinic["id"], vaccine, dose_label)).fetchone()
            save_dose(db, clinic, user, same["id"] if same else None, vaccine, dose_label, days)
    return {"rows": rows, "problems": problems}


# ----------------------------------------------------------------------------------------------------------------------------- records
def record(db, clinic, user, pid, dose_id, given_on=None, batch_no="", site="", now=None):
    cid, today = clinic["id"], _today(clinic, now)
    person = P.get(db, cid, pid) if _is_id(pid) else None
    if not person:
        raise ImmuniseError("That person was not found.")
    if person["anonymised_on"]:
        raise ImmuniseError("That person has been anonymised.")
    dose = db.execute("SELECT * FROM vaccine_doses WHERE id = ? AND clinic_id = ?", (dose_id, cid)).fetchone() if _is_id(dose_id) else None
    if not dose:
        raise ImmuniseError("Pick the dose, from the schedule.")
    day = today if given_on in (None, "") else _date(given_on)
    if day > today:
        raise ImmuniseError("The date cannot be in the future.")
    try:
        born = date.fromisoformat((person["dob"] or "")[:10])
    except ValueError:
        born = None
    if born and day < born:
        raise ImmuniseError("The date cannot be before the person was born.")
    batch_no = batch_no.strip() if isinstance(batch_no, str) else ""
    if len(batch_no) > 40:
        raise ImmuniseError("Keep the batch number to 40 characters or fewer.")
    if site not in ("", None) and site not in SITES:
        raise ImmuniseError("Pick where it was given, from the list.")
    if db.execute("SELECT 1 FROM immunisations WHERE clinic_id = ? AND patient_id = ? AND dose_id = ? AND void_reason = ''", (cid, pid, dose_id)).fetchone():
        raise ImmuniseError("That dose is already recorded for this person.")
    move_id = None
    if dose["stock_item_id"]:                                  # 0.124: one unit is taken from the vaccine's stock
        move_id, batch_no = _take_one(db, clinic, user, dose["stock_item_id"], batch_no)
    iid = db.execute("INSERT INTO immunisations(clinic_id, patient_id, dose_id, given_on, batch_no, site, given_by, stock_move_id) VALUES (?,?,?,?,?,?,?,?)",
                     (cid, pid, dose_id, day.isoformat(), batch_no, site or "", user["id"], move_id)).lastrowid
    audit.log(db, cid, user["id"], "immunise.give", "immunisation", iid)
    return iid


def strike(db, clinic, user, iid, reason, now=None, put_back=False):
    cid, today = clinic["id"], _today(clinic, now)
    row = db.execute("SELECT * FROM immunisations WHERE id = ? AND clinic_id = ?", (iid, cid)).fetchone() if _is_id(iid) else None
    if not row:
        raise ImmuniseError("That record was not found.")
    if row["void_reason"]:
        raise ImmuniseError("That record is already struck out.")
    if row["given_by"] != user["id"] and not permissions.can_sign(user):
        raise ImmuniseError("Only the person who recorded it, a dentist or a manager can strike it out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise ImmuniseError("Pick why it is struck out, from the list.")
    n = db.execute("UPDATE immunisations SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ? AND void_reason = ''",
                   (reason, today.isoformat(), user["id"], iid, cid)).rowcount
    if n != 1:
        raise ImmuniseError("That record has just changed. Look at it again.")
    if not isinstance(put_back, bool):
        raise ImmuniseError("Say whether the dose goes back into stock.")
    if put_back:
        if not row["stock_move_id"]:
            raise ImmuniseError("This dose was not taken from stock, so nothing goes back.")
        _put_back(db, clinic, user, row["stock_move_id"], "Immunisation struck out, dose not given")
    audit.log(db, cid, user["id"], "immunise.strike", "immunisation", iid, reason + (":back" if put_back else ""))


# ----------------------------------------------------------------------------------------------------------------------------- what to show
def _born(person):
    try:
        return date.fromisoformat((person["dob"] or "")[:10])
    except (TypeError, ValueError):
        return None


def card(db, clinic, pid, now=None):
    """One person's immunisation card: every dose in use with its due date and state, and every record, struck-out ones included."""
    cid, today = clinic["id"], _today(clinic, now)
    person = P.get(db, cid, pid)
    born = _born(person) if person else None
    given = {r["dose_id"]: dict(r) for r in db.execute("SELECT * FROM immunisations WHERE clinic_id = ? AND patient_id = ? AND void_reason = ''",
                                                       (cid, pid)).fetchall()}
    rows = []
    for d in doses(db, cid, active_only=True):
        due = born + timedelta(days=d["due_age_days"]) if born else None
        g = given.get(d["id"])
        state = "given" if g else ("due" if due and due <= today else ("to_come" if due else "no_birth_date"))
        rows.append({**dict(d), "due_on": due.isoformat() if due else None, "state": state, "given": g, "age": age_text(d["due_age_days"]),
                     "days_due": (today - due).days if state == "due" else 0})
    records = [dict(r) for r in db.execute("""SELECT i.*, v.vaccine, v.dose_label, u.display_name AS given_name FROM immunisations i
                                              JOIN vaccine_doses v ON v.id = i.dose_id AND v.clinic_id = i.clinic_id LEFT JOIN users u ON u.id = i.given_by
                                              WHERE i.clinic_id = ? AND i.patient_id = ? ORDER BY i.given_on DESC, i.id DESC""", (cid, pid)).fetchall()]
    return {"rows": rows, "records": records, "born": born.isoformat() if born else None, "due": sum(1 for r in rows if r["state"] == "due")}


def due_list(db, clinic, max_age_days=5 * 365, now=None):
    """Everyone up to an age with at least one dose due, the longest due first."""
    cid, today = clinic["id"], _today(clinic, now)
    if not _is_id(max_age_days) or not 0 < max_age_days <= 36500:
        raise ImmuniseError("Give the age as a whole number of days, weeks, months or years.")
    sched = doses(db, cid, active_only=True)
    if not sched:
        return {"rows": [], "today": today.isoformat()}
    oldest = (today - timedelta(days=max_age_days)).isoformat()
    out = []
    for p in db.execute("""SELECT id, first_name, last_name, dob FROM patients WHERE clinic_id = ? AND anonymised_on IS NULL AND dob IS NOT NULL AND dob != ''
                           AND substr(dob, 1, 10) >= ? AND substr(dob, 1, 10) <= ?""", (cid, oldest, today.isoformat())).fetchall():
        born = _born(p)
        if not born:
            continue
        given = {r[0] for r in db.execute("SELECT dose_id FROM immunisations WHERE clinic_id = ? AND patient_id = ? AND void_reason = ''", (cid, p["id"]))}
        due = [((today - (born + timedelta(days=d["due_age_days"]))).days, d["id"]) for d in sched
               if d["id"] not in given and born + timedelta(days=d["due_age_days"]) <= today]
        if due:
            longest = max(due, key=lambda x: (x[0], -x[1]))
            out.append({"patient_id": p["id"], "name": f"{p['first_name']} {p['last_name']}", "dob": born.isoformat(), "due": len(due),
                        "longest": longest[0], "first_dose_id": longest[1]})
    out.sort(key=lambda r: (-r["longest"], r["name"], r["patient_id"]))
    return {"rows": out, "today": today.isoformat()}


# ----------------------------------------------------------------------------------------------------------------------------- reminders (0.121)
def _key(pid, dose_id):
    return f"imm:{pid}:{dose_id}"


def queue_reminders(db, clinic, user, max_age_days=5 * 365, now=None):
    """Put an "immunisation due" message on the send list for everyone on the due list whose record agrees to care messages. The message names
    the person and the clinic, never a vaccine. One message per person for the longest-due dose; when that dose is recorded, the message is
    dropped from the list and the next run can queue one for the next dose. Returns how many were queued, left out for no consent, and already
    on the list."""
    from . import outbox
    cid, today = clinic["id"], _today(clinic, now)
    if user["role"] == "front_desk":
        raise ImmuniseError("Only clinical staff can send immunisation reminders.")
    out = {"queued": 0, "no_consent": 0, "already": 0}
    for row in due_list(db, clinic, max_age_days, now=now)["rows"]:
        ok = db.execute("SELECT reminders_ok, status FROM patients WHERE id = ? AND clinic_id = ?", (row["patient_id"], cid)).fetchone()
        if not (ok and ok["reminders_ok"] and ok["status"] == "active"):
            out["no_consent"] += 1
            continue
        if outbox._enqueue(db, cid, row["patient_id"], "immunisation_due", "care", today.isoformat(), _key(row["patient_id"], row["first_dose_id"])):
            out["queued"] += 1
        else:
            out["already"] += 1
    audit.log(db, cid, user["id"], "immunise.remind", "clinic", cid, f"{out['queued']} queued")
    return out


def still_due(db, clinic, pid, key, now=None):
    """For the send list: is the dose this queued message was about still in use, due and not recorded for the person?"""
    parts = (key or "").split(":")
    if len(parts) != 3 or parts[0] != "imm" or parts[1] != str(pid) or not parts[2].isdigit():
        return False
    dose_id = int(parts[2])
    rows = card(db, clinic, pid, now=now)["rows"]
    return any(r["id"] == dose_id and r["state"] == "due" for r in rows)


# ----------------------------------------------------------------------------------------------------------------------------- stock (0.124)
def _take_one(db, clinic, user, item_id, batch_no):
    """Take one unit of a vaccine from stock. With a batch number typed, from that batch only; without one, from the batch that expires first.
    Only batches in date and not recalled are used. Returns the move's id and the batch number to record."""
    from . import stock
    try:
        if batch_no:
            good = [b for b in stock.usable(db, clinic, item_id) if (b["batch_no"] or "") == batch_no.upper() and b["qty"] > 0]
            if not good:
                raise ImmuniseError("That batch is not in stock, or it has expired or been recalled.")
            return stock.move(db, clinic, user["id"], item_id, "use", 1, note="Immunisation", from_move_id=good[0]["id"]), good[0]["batch_no"]
        taken = stock.take(db, clinic, user["id"], item_id, 1, note="Immunisation")
        return taken[0][0], taken[0][1]["batch_no"] or ""
    except stock.StockError as exc:
        raise ImmuniseError(str(exc))


def _put_back(db, clinic, user, move_id, note):
    """Put back into its batch what one move took out."""
    from . import stock
    m = db.execute("SELECT * FROM stock_moves WHERE id = ? AND clinic_id = ?", (move_id, clinic["id"])).fetchone()
    try:
        stock.move(db, clinic, user["id"], m["item_id"], "adjust", -m["qty"], note=note, from_move_id=m["from_move_id"])
    except stock.StockError as exc:
        raise ImmuniseError(str(exc))


def link_stock(db, clinic, user, dose_id, item_id):
    """A manager links a dose of the schedule to the stock item it is given from, or unlinks it (item_id None)."""
    from . import stock
    cid = clinic["id"]
    if user["role"] != "manager":
        raise ImmuniseError("Only a manager can change the immunisation schedule.")
    if not _is_id(dose_id) or not db.execute("SELECT 1 FROM vaccine_doses WHERE id = ? AND clinic_id = ?", (dose_id, cid)).fetchone():
        raise ImmuniseError("That dose was not found.")
    if item_id is not None:
        item = stock.get_item(db, cid, item_id) if _is_id(item_id) else None
        if not item or not item["active"]:
            raise ImmuniseError("Pick a stock item that is in use.")
    db.execute("UPDATE vaccine_doses SET stock_item_id = ? WHERE id = ? AND clinic_id = ?", (item_id, dose_id, cid))
    audit.log(db, cid, user["id"], "immunise.stock_link", "vaccine_dose", dose_id, "linked" if item_id else "unlinked")
