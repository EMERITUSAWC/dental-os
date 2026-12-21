"""A person's numbers from outside the clinic (0.231): Ghana Card number, NHIS membership number, passport number, or another number.

Each number is kept as typed, in capitals with single spaces, and belongs to one person in the clinic: the same number on a second record
is refused, so a person cannot be registered twice by mistake under the same card. A person has at most one number of each kind except
"other". The patient search finds a person by any of their numbers. The format of a Ghana Card number is not checked: the National
Identification Authority's public pages do not set it out, so no rule is built in.

When a record is anonymised its numbers are removed. The activity log says which kind of number was added or removed, never the number."""
import re

from . import audit, patients as P

KINDS = {"ghana_card": "Ghana Card number", "nhis": "NHIS membership number", "passport": "Passport number", "other": "Other number"}
ONE_EACH = ("ghana_card", "nhis", "passport")


class IdentifierError(Exception):
    pass


def normalise(value):
    """The number in capitals with single spaces, or None when it is not 3 to 40 letters, digits, spaces, dashes or slashes."""
    if not isinstance(value, str):
        return None
    v = re.sub(r"\s+", " ", value.strip().upper())
    return v if re.fullmatch(r"[A-Z0-9](?:[A-Z0-9 /\-]{1,38})[A-Z0-9]", v) else None


def for_patient(db, cid, pid):
    return db.execute("SELECT * FROM patient_identifiers WHERE clinic_id = ? AND patient_id = ? ORDER BY kind, id", (cid, pid)).fetchall()


def find(db, cid, kind, value):
    """The id of the person with this number, or None."""
    v = normalise(value)
    if not v or kind not in KINDS:
        return None
    row = db.execute("SELECT patient_id FROM patient_identifiers WHERE clinic_id = ? AND kind = ? AND value = ?", (cid, kind, v)).fetchone()
    return row["patient_id"] if row else None


def check(db, cid, pid, kind, value):
    """The number as it would be kept. Raises IdentifierError with the reason when it cannot be added."""
    if kind not in KINDS:
        raise IdentifierError("Pick the kind of number from the list.")
    v = normalise(value)
    if not v:
        raise IdentifierError("Give the number as 3 to 40 letters and digits (spaces, dashes and slashes are kept).")
    owner = find(db, cid, kind, v)
    if owner == pid:
        raise IdentifierError("That number is already on this record.")
    if owner is not None:
        raise IdentifierError("That number is already on another person's record. If they are the same person, join the two records with the merge tool.")
    if kind in ONE_EACH and db.execute("SELECT 1 FROM patient_identifiers WHERE clinic_id = ? AND patient_id = ? AND kind = ?",
                                       (cid, pid, kind)).fetchone():
        raise IdentifierError("This person already has a number of that kind. Remove it first.")
    return v


def add(db, clinic, user_id, pid, kind, value, stamp=None):
    cid = clinic["id"]
    person = P.get(db, cid, pid) if isinstance(pid, int) and not isinstance(pid, bool) else None
    if not person:
        raise IdentifierError("That person was not found.")
    if person["anonymised_on"]:
        raise IdentifierError("That person has been anonymised.")
    v = check(db, cid, pid, kind, value)
    iid = db.execute("INSERT INTO patient_identifiers(clinic_id, patient_id, kind, value, added_by) VALUES (?,?,?,?,?)",
                     (cid, pid, kind, v, user_id)).lastrowid
    audit.log(db, cid, user_id, "identifier.add", "patient", pid, kind)
    return iid


def remove(db, clinic, user_id, pid, identifier_id):
    cid = clinic["id"]
    row = db.execute("SELECT * FROM patient_identifiers WHERE id = ? AND clinic_id = ? AND patient_id = ?",
                     (identifier_id, cid, pid)).fetchone() if isinstance(identifier_id, int) and not isinstance(identifier_id, bool) else None
    if not row:
        raise IdentifierError("That number was not found.")
    db.execute("DELETE FROM patient_identifiers WHERE id = ?", (row["id"],))
    audit.log(db, cid, user_id, "identifier.remove", "patient", pid, row["kind"])
