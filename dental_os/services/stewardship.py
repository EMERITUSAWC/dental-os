"""Antibiotic stewardship by WHO AWaRe group (version 0.151).

WHO sorts antibiotics into three groups in its AWaRe classification: Access (first and second choices, with a lower risk of resistance), Watch
(a higher risk of resistance, to be watched as a priority) and Reserve (last-resort antibiotics). At the UN General Assembly in September 2024,
world leaders agreed that at least 70% of the antibiotics used for human health should come from the Access group.

The clinic marks each antibiotic in its own drug list with its group. No list is shipped with the code: WHO updates the classification, and a
group typed from memory would be wrong. The report counts the antibiotic lines on prescriptions written between two dates by group, from the
drug's group as marked now, so marking a drug later also sorts its earlier prescriptions. It shows the share from Access against the 70% line,
the lines from Reserve one by one for review, and how many active drugs on the list nobody has looked at yet (neither a group nor marked as not
an antibiotic). Cancelled prescriptions are left out.
Audit entries say what changed and the group picked, never a person or a medicine name."""

from . import audit
from .maternity import MaternityError as StewardshipError
from .timeutil import parse_date

GROUPS = {"access": "Access", "watch": "Watch", "reserve": "Reserve"}
TARGET = 70


def _id(value):
    return isinstance(value, int) and not isinstance(value, bool)


def set_group(db, clinic, user, drug_id, group):
    """Mark a drug in the clinic's list with its AWaRe group, or 'none' when it is not an antibiotic. Managers only."""
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise StewardshipError("Only a manager can mark antibiotic groups.")
    row = db.execute("SELECT * FROM drugs WHERE id = ? AND clinic_id = ?", (drug_id, cid)).fetchone() if _id(drug_id) else None
    if not row:
        raise StewardshipError("That drug was not found.")
    if not isinstance(group, str) or (group not in GROUPS and group != "none"):
        raise StewardshipError("Pick Access, Watch, Reserve or not an antibiotic.")
    db.execute("UPDATE drugs SET aware = ? WHERE id = ? AND clinic_id = ?", (group, drug_id, cid))
    audit.log(db, cid, user["id"], "aware.set", "drug", drug_id, group)


def drug_list(db, cid):
    return db.execute("SELECT id, name, strength, form, active, aware FROM drugs WHERE clinic_id = ? ORDER BY lower(name), id", (cid,)).fetchall()


def report(db, clinic, start, end):
    """Antibiotic prescription lines between two dates (at most a year apart) by AWaRe group, the Access share against the 70% line, the Reserve
    lines, and the drugs not marked yet (active ones only)."""
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise StewardshipError("Give both dates as 2026-12-31.")
    if last < first:
        raise StewardshipError("The end date must not be before the start date.")
    if (last - first).days > 366:
        raise StewardshipError("Pick a range of one year or less.")
    cid = clinic["id"]
    rows = db.execute("""SELECT i.id, i.name, i.strength, d.aware, r.issued_on, r.id AS rx_id, p.id AS patient_id, p.first_name, p.last_name,
                                pr.name AS prescriber
                         FROM prescription_items i JOIN prescriptions r ON r.id = i.prescription_id AND r.clinic_id = i.clinic_id
                         JOIN drugs d ON d.id = i.drug_id AND d.clinic_id = i.clinic_id
                         JOIN patients p ON p.id = r.patient_id AND p.clinic_id = r.clinic_id
                         LEFT JOIN providers pr ON pr.id = r.provider_id
                         WHERE i.clinic_id = ? AND r.status = 'issued' AND d.aware IN ('access','watch','reserve') AND substr(r.issued_on, 1, 10) BETWEEN ? AND ?
                         ORDER BY r.issued_on, i.id""", (cid, first.isoformat(), last.isoformat())).fetchall()
    counts = {g: sum(1 for r in rows if r["aware"] == g) for g in GROUPS}
    total = len(rows)
    share = round(100 * counts["access"] / total) if total else None
    unmarked = db.execute("SELECT COUNT(*) FROM drugs WHERE clinic_id = ? AND active = 1 AND aware = ''", (cid,)).fetchone()[0]
    return {"total": total, "counts": counts, "access_share": share, "below_target": share is not None and share < TARGET,
            "reserve": [dict(r) for r in rows if r["aware"] == "reserve"], "unmarked": unmarked}
