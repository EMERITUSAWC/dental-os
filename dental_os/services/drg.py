"""Tariff group suggestions from diagnoses (version 0.105): help staff pick the right group, for example the NHIS G-DRG, for a visit.

The NHIA's claims manual groups every service under the Ghana Diagnosis Related Groupings (G-DRGs), and a hospital is paid by the group
it claims. Version 0.94 lets staff pick the group by hand. This version suggests one, from two sources, and staff still choose:

  1. The clinic's own rules: a diagnosis (an ICD-10 code such as E11.9, or its three-character category such as E11) points to a tariff
     group. A manager keeps the rules, one at a time or by importing a CSV or Excel file with a diagnosis column and a group code column.
     No rules are shipped: the official grouping belongs to the NHIA and changes, so the clinic imports or types its own.
  2. What the clinic did before: the groups this clinic has charged with the same diagnosis, most used first.

The diagnoses looked at for a visit are the person's open problems (0.99) and the diagnoses on their treatments dated from the day they
arrived to the day the visit ended. A rule for the exact code beats a rule for its category. Only groups that apply to the kind of visit
(or to theatre cases) are suggested. A suggestion is never charged by itself. Audit entries say what happened and never carry words typed
by anyone. No web framework here."""
import re

from . import audit, migrate
from .billing import _begin
from .ghclaims import CODE

MAX_ROWS = 5000
IMPORT_COLUMNS = {"dx": {"diagnosis", "icd-10", "icd10", "icd 10", "icd", "dx", "diagnosis code", "icd-10 code", "icd code"},
                  "group": {"group", "group code", "g-drg", "gdrg", "g drg", "drg", "tariff code", "code"}}


class DrgError(Exception):
    pass


def _manager(user):
    if user["role"] != "manager":
        raise DrgError("Only a manager can change the diagnosis rules.")


def _dx(value):
    text = (value or "").strip().upper() if isinstance(value, str) else ""
    if not CODE.match(text):
        raise DrgError("A diagnosis looks like E11.9 or E11: a letter, two digits, and maybe a point and one or two more.")
    return text


def _group_by_code(db, cid, code):
    code = (code or "").strip() if isinstance(code, str) else ""
    row = db.execute("""SELECT c.id FROM tariff_groups t JOIN procedure_codes c ON c.id = t.code_id
                        WHERE t.clinic_id = ? AND c.code = ?""", (cid, code)).fetchone() if code else None
    if not row:
        raise DrgError("That group code is not on the clinic's tariff list.")
    return row["id"]


def _group_by_id(db, cid, code_id):
    if not isinstance(code_id, int) or isinstance(code_id, bool):
        try:
            code_id = int(code_id)
        except (TypeError, ValueError):
            raise DrgError("Pick a tariff group from the list.")
    if not db.execute("SELECT 1 FROM tariff_groups WHERE clinic_id = ? AND code_id = ?", (cid, code_id)).fetchone():
        raise DrgError("Pick a tariff group from the list.")
    return code_id


def rules(db, cid):
    return db.execute("""SELECT r.id, r.dx, r.code_id, c.code, c.name, t.applies_to FROM drg_rules r
                         JOIN procedure_codes c ON c.id = r.code_id JOIN tariff_groups t ON t.code_id = r.code_id AND t.clinic_id = r.clinic_id
                         WHERE r.clinic_id = ? ORDER BY r.dx, c.code""", (cid,)).fetchall()


def _add(db, cid, user_id, dx, code_id):
    if db.execute("SELECT 1 FROM drg_rules WHERE clinic_id = ? AND dx = ? AND code_id = ?", (cid, dx, code_id)).fetchone():
        return False
    db.execute("INSERT INTO drg_rules(clinic_id, dx, code_id, created_by) VALUES (?,?,?,?)", (cid, dx, code_id, user_id))
    return True


def add_rule(db, clinic, user, dx, code_id):
    _manager(user)
    cid = clinic["id"]
    dx = _dx(dx)
    code_id = _group_by_id(db, cid, code_id)
    if not _add(db, cid, user["id"], dx, code_id):
        raise DrgError("That rule is already on the list.")
    audit.log(db, cid, user["id"], "drg.rule_add", "clinic", cid, dx)


def remove_rule(db, clinic, user, rule_id):
    _manager(user)
    cid = clinic["id"]
    row = db.execute("SELECT * FROM drg_rules WHERE id = ? AND clinic_id = ?", (rule_id, cid)).fetchone()
    if not row:
        raise DrgError("That rule was not found.")
    db.execute("DELETE FROM drg_rules WHERE id = ?", (row["id"],))
    audit.log(db, cid, user["id"], "drg.rule_remove", "clinic", cid, row["dx"])


def _columns(header):
    found = {}
    for i, h in enumerate(header):
        n = re.sub(r"[_\s]+", " ", (h or "").replace("﻿", "").strip().lower())
        for field, names in IMPORT_COLUMNS.items():
            if field not in found and n in names:
                found[field] = i
    return found


def import_rules(db, clinic, user, file_name, data, keep=False):
    """Bring rules in from a CSV or Excel file with a diagnosis column and a group code column. Without keep, everything is undone, so
    the result is a true preview. Returns {"new", "already", "rows", "problems": [{"file", "line", "text"}]}. The file is not kept."""
    _manager(user)
    cid = clinic["id"]
    try:
        files = migrate.files_in(file_name, data)
    except migrate.MigrateError as exc:
        raise DrgError(str(exc))
    usable = [(name, rows, _columns(header)) for name, header, rows in files]
    usable = [u for u in usable if {"dx", "group"} <= set(u[2])]
    if not usable:
        raise DrgError("No sheet or file has the two columns needed: diagnosis and group code.")
    if sum(len(u[1]) for u in usable) > MAX_ROWS:
        raise DrgError("That list has more than 5,000 rows. Split it into smaller files.")
    _begin(db)
    out = {"new": 0, "already": 0, "rows": 0, "problems": []}
    try:
        for name, rows, cols in usable:
            for line, cells in enumerate(rows, start=2):
                if not any((c or "").strip() for c in cells):
                    continue
                out["rows"] += 1
                get = lambda f: cells[cols[f]] if cols[f] < len(cells) else ""          # noqa: E731
                try:
                    dx, code_id = _dx(get("dx")), _group_by_code(db, cid, get("group"))
                    out["new" if _add(db, cid, user["id"], dx, code_id) else "already"] += 1
                except DrgError as exc:
                    out["problems"].append({"file": name, "line": line, "text": str(exc)})
    except Exception:
        db.rollback()
        raise
    if keep:
        audit.log(db, cid, user["id"], "drg.import", "clinic", cid, f"{out['new']} new, {len(out['problems'])} not read")
        db.commit()
    else:
        db.rollback()
    return out


# ------------------------------------------------------------------------------------------------------------------------------ suggesting
def diagnoses_for(db, cid, patient_id, first_day, last_day):
    """The person's open problem codes and the diagnoses on their planned or done treatments dated within the days given, sorted."""
    found = {r["code"] for r in db.execute("SELECT code FROM patient_problems WHERE clinic_id = ? AND patient_id = ? AND status = 'active'",
                                           (cid, patient_id))}
    if first_day and last_day:
        found |= {r["dx_code"] for r in db.execute(
            """SELECT dx_code FROM procedures WHERE clinic_id = ? AND patient_id = ? AND dx_code IS NOT NULL AND dx_code != ''
               AND status IN ('planned', 'done') AND COALESCE(done_on, planned_on) BETWEEN ? AND ?""",
            (cid, patient_id, first_day, last_day))}
    return sorted(found)


def suggest(db, cid, applies_to, dx_codes, limit=3):
    """Tariff groups for these diagnoses that apply to this kind of visit or case, best first. Each has code_id, code, name, fee_p,
    rule_for (diagnoses whose exact rule points to it), category_for (diagnoses whose category rule points to it) and used (how many times
    the clinic charged it with one of these diagnoses)."""
    dx_codes = [d for d in dict.fromkeys(dx_codes or []) if d]
    if not dx_codes:
        return []
    found = {}

    def entry(row):
        return found.setdefault(row["code_id"], {"code_id": row["code_id"], "code": row["code"], "name": row["name"], "fee_p": row["fee_p"],
                                                 "rule_for": [], "category_for": [], "used": 0})
    for dx in dx_codes:
        for r in db.execute("""SELECT r.dx, c.id AS code_id, c.code, c.name, c.fee_p FROM drg_rules r
                               JOIN procedure_codes c ON c.id = r.code_id JOIN tariff_groups t ON t.code_id = c.id AND t.clinic_id = r.clinic_id
                               WHERE r.clinic_id = ? AND t.applies_to = ? AND (r.dx = ? OR r.dx = ?)""", (cid, applies_to, dx, dx[:3])):
            e = entry(r)
            (e["rule_for"] if r["dx"] == dx else e["category_for"]).append(dx)
    marks = ",".join("?" * len(dx_codes))
    for r in db.execute(f"""SELECT c.id AS code_id, c.code, c.name, c.fee_p, COUNT(*) AS n FROM procedures pr
                            JOIN procedure_codes c ON c.id = pr.code_id JOIN tariff_groups t ON t.code_id = c.id AND t.clinic_id = pr.clinic_id
                            WHERE pr.clinic_id = ? AND pr.status = 'done' AND t.applies_to = ? AND pr.dx_code IN ({marks})
                            GROUP BY c.id, c.code, c.name, c.fee_p""", (cid, applies_to, *dx_codes)):
        entry(r)["used"] = r["n"]
    ranked = sorted(found.values(), key=lambda e: (-len(e["rule_for"]), -len(e["category_for"]), -e["used"], e["code"]))
    return ranked[:limit]


def for_visit(db, cid, patient_id, visit):
    """Suggestions for one finished visit of this person, with the diagnoses they were drawn from."""
    dx = diagnoses_for(db, cid, patient_id, (visit["arrived_at"] or visit["ended_at"] or "")[:10], (visit["ended_at"] or "")[:10])
    return {"dx": dx, "groups": suggest(db, cid, visit["visit_type"], dx)}


def for_case(db, cid, patient_id, case):
    """Suggestions for one finished theatre case of this person: the diagnoses of the day they left theatre, and their open problems."""
    day = (case["patient_out_at"] or "")[:10]
    dx = diagnoses_for(db, cid, patient_id, day, day)
    return {"dx": dx, "groups": suggest(db, cid, "theatre", dx)}
