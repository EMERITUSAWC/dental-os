"""0.245: what kind of place the clinic is. A dental clinic does not see the hospital pages (wards, theatre, emergency, maternity and the
rest) in its menus or on a patient's tabs; a hospital does. A manager of a dental clinic can switch the hospital pages on. This only
hides links: no record is deleted or locked, a page reached by its address still opens for the same people as before, and switching
the pages on again shows every record that was made."""
from . import audit

KINDS = {"dental": "Dental clinic", "hospital": "Hospital"}


class FacilityError(ValueError):
    pass


def settings(db, cid):
    """The clinic's choice. A clinic that has never chosen is treated as a hospital, so nothing it already sees goes missing."""
    row = db.execute("SELECT kind, hospital_pages FROM clinic_facility WHERE clinic_id = ?", (cid,)).fetchone()
    if not row:
        return {"kind": "hospital", "hospital_pages": True, "chosen": False}
    return {"kind": row["kind"], "hospital_pages": row["kind"] == "hospital" or bool(row["hospital_pages"]), "chosen": True}


def hospital_on(db, cid):
    return settings(db, cid)["hospital_pages"]


def save(db, clinic, user, kind, hospital_pages=False, now=None):
    if user["role"] != "manager":
        raise FacilityError("Only a manager can change what kind of clinic this is.")
    if not isinstance(kind, str) or kind not in KINDS:
        raise FacilityError("Pick a dental clinic or a hospital.")
    pages = 1 if kind == "hospital" or hospital_pages is True else 0
    cid = clinic["id"]
    if db.execute("SELECT 1 FROM clinic_facility WHERE clinic_id = ?", (cid,)).fetchone():
        db.execute("UPDATE clinic_facility SET kind = ?, hospital_pages = ?, changed_by = ?, changed_at = datetime('now') WHERE clinic_id = ?",
                   (kind, pages, user["id"], cid))
    else:
        db.execute("INSERT INTO clinic_facility(clinic_id, kind, hospital_pages, changed_by) VALUES (?, ?, ?, ?)", (cid, kind, pages, user["id"]))
    audit.log(db, cid, user["id"], "clinic.kind", "clinic", cid, f"{kind}, hospital pages {'on' if pages else 'off'}")


def set_at_setup(db, cid, kind):
    """When a clinic is made from the command line: a new clinic says what it is from the start when it is given."""
    if kind not in KINDS:
        raise FacilityError("The kind must be dental or hospital.")
    db.execute("INSERT INTO clinic_facility(clinic_id, kind, hospital_pages) VALUES (?, ?, ?)", (cid, kind, 1 if kind == "hospital" else 0))
