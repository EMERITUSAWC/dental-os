"""Bed cleaning (version 0.222). A clinic can choose that a bed that is let go (the person moved, left the bed or went home) must be marked
clean before it is given to someone else. The step is off until a manager turns it on, so wards that clean between patients without
recording it keep working as before.

When the step is on, each bed let go starts a cleaning: the bed shows as waiting to be cleaned, it is not offered as a free bed, and
giving it to someone is refused. Clinical staff mark it clean; the cleaning keeps when the bed was let go and when it was marked clean, so
a report can show how long beds waited. Turning the step off marks every waiting bed clean at that moment, so no bed is left stuck.
Audit entries say what happened and never carry words typed by anyone. No web framework here."""
from . import audit, permissions
from .timeutil import now_local, to_str


class CleaningError(Exception):
    pass


def is_on(db, cid):
    row = db.execute("SELECT cleaning_step FROM bed_settings WHERE clinic_id = ?", (cid,)).fetchone()
    return bool(row and row["cleaning_step"])


def set_on(db, clinic, user, on, now=None):
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise CleaningError("Only a manager can change the cleaning step.")
    if not isinstance(on, bool):
        raise CleaningError("Choose whether beds must be marked clean.")
    if db.execute("SELECT 1 FROM bed_settings WHERE clinic_id = ?", (cid,)).fetchone():
        db.execute("UPDATE bed_settings SET cleaning_step = ?, updated_by = ?, updated_at = datetime('now') WHERE clinic_id = ?", (int(on), user["id"], cid))
    else:
        db.execute("INSERT INTO bed_settings(clinic_id, cleaning_step, updated_by) VALUES (?,?,?)", (cid, int(on), user["id"]))
    if not on:
        stamp = to_str(now or now_local(clinic["timezone"]))
        db.execute("""UPDATE bed_cleanings SET cleaned_at = CASE WHEN freed_at > ? THEN freed_at ELSE ? END, cleaned_by = ?
                      WHERE clinic_id = ? AND cleaned_at IS NULL""", (stamp, stamp, user["id"], cid))
        db.execute("UPDATE beds SET needs_cleaning = 0 WHERE clinic_id = ? AND needs_cleaning = 1", (cid,))
    audit.log(db, cid, user["id"], "bed.cleaning_step", "clinic", cid, "on" if on else "off")


def freed(db, cid, bed_ids, at):
    """Beds that were just let go, at `at`. With the step on, each waits to be cleaned. Called by wards and visits."""
    if not bed_ids or not is_on(db, cid):
        return
    for bid in sorted(set(bed_ids)):
        if db.execute("SELECT 1 FROM bed_cleanings WHERE bed_id = ? AND cleaned_at IS NULL", (bid,)).fetchone():
            continue
        db.execute("INSERT INTO bed_cleanings(clinic_id, bed_id, freed_at) VALUES (?,?,?)", (cid, bid, at))
        db.execute("UPDATE beds SET needs_cleaning = 1 WHERE id = ? AND clinic_id = ?", (bid, cid))


def open_beds(db, cid, visit_id):
    """The beds a visit is in now: what will be let go when it ends."""
    return [r["bed_id"] for r in db.execute("SELECT bed_id FROM bed_stays WHERE clinic_id = ? AND visit_id = ? AND ended_at IS NULL", (cid, visit_id))]


def clean(db, clinic, user, bed_id, now=None):
    """Clinical staff mark a bed clean. It is free again at once."""
    cid = clinic["id"]
    if not user or not permissions.can_clinical(user):
        raise CleaningError("Only clinical staff can mark a bed clean.")
    bed = db.execute("SELECT * FROM beds WHERE id = ? AND clinic_id = ?", (bed_id, cid)).fetchone() \
        if isinstance(bed_id, int) and not isinstance(bed_id, bool) else None
    if not bed:
        raise CleaningError("That bed was not found.")
    row = db.execute("SELECT * FROM bed_cleanings WHERE bed_id = ? AND clinic_id = ? AND cleaned_at IS NULL", (bed_id, cid)).fetchone()
    if not row or not bed["needs_cleaning"]:
        raise CleaningError("That bed is not waiting to be cleaned.")
    stamp = to_str(now or now_local(clinic["timezone"]))
    if stamp < row["freed_at"]:
        stamp = row["freed_at"]
    db.execute("UPDATE bed_cleanings SET cleaned_at = ?, cleaned_by = ? WHERE id = ?", (stamp, user["id"], row["id"]))
    db.execute("UPDATE beds SET needs_cleaning = 0 WHERE id = ? AND clinic_id = ?", (bed_id, cid))
    audit.log(db, cid, user["id"], "bed.cleaned", "bed", bed_id)


def waiting(db, cid):
    """Beds waiting to be cleaned now, the longest waiting first."""
    return db.execute("""SELECT c.bed_id, c.freed_at, b.label, w.name AS ward_name FROM bed_cleanings c JOIN beds b ON b.id = c.bed_id
                         JOIN wards w ON w.id = b.ward_id WHERE c.clinic_id = ? AND c.cleaned_at IS NULL ORDER BY c.freed_at, c.id""", (cid,)).fetchall()
