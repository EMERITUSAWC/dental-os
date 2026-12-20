"""Intermittent preventive treatment of malaria in pregnancy with sulfadoxine-pyrimethamine, IPTp-SP (version 0.138). A clinician records each
dose given in an ongoing pregnancy. The rules follow the WHO policy brief on IPTp-SP (WHO/HTM/GMP/2014.4, revised January 2014):
- "Starting as early as possible in the second trimester, IPTp-SP is recommended for all pregnant women at each scheduled antenatal care (ANC)
  visit until the time of delivery, provided that the doses are given at least one month apart."
- "SP should not be given during the first trimester of pregnancy." The second trimester is taken here as from 13 weeks (day 91).
- "SP should not be administered to women receiving co-trimoxazole prophylaxis", so a pregnancy marked as on co-trimoxazole takes no dose.
- The brief sets no number of doses, so none is built in as a target; the summary counts women by doses received.
A dose is "due" when the pregnancy is going on, has reached 13 weeks, is not marked as on co-trimoxazole, and the last standing dose was at least
one calendar month ago (or there is none). The mark is a prompt for the antenatal visit; giving it is the clinician's decision.
Audit entries say what happened, never a note."""
from datetime import date

from . import audit, permissions
from .maternity import STRIKE_REASONS, MaternityError, _date, _is_id, _today, gestation, get as get_pregnancy
from .tb import add_months

FROM_DAYS = 13 * 7


def set_cotrimoxazole(db, clinic, user, pregnancy_id, on):
    cid = clinic["id"]
    preg = get_pregnancy(db, cid, pregnancy_id)
    if not preg or preg["status"] != "ongoing":
        raise MaternityError("That pregnancy is not going on.")
    if not isinstance(on, bool):
        raise MaternityError("Say yes or no for co-trimoxazole.")
    db.execute("UPDATE pregnancies SET on_cotrimoxazole = ? WHERE id = ? AND clinic_id = ?", (1 if on else 0, pregnancy_id, cid))
    audit.log(db, cid, user["id"], "iptp.cotrimoxazole", "pregnancy", pregnancy_id, "on" if on else "off")


def _kept(db, cid, pregnancy_id):
    return db.execute("SELECT * FROM iptp_doses WHERE clinic_id = ? AND pregnancy_id = ? AND void_reason = '' ORDER BY given_on, id",
                      (cid, pregnancy_id)).fetchall()


def give(db, clinic, user, pregnancy_id, given_on=None, now=None):
    """Record a dose of IPTp-SP given in an ongoing pregnancy. Returns its id."""
    cid, today = clinic["id"], _today(clinic, now)
    preg = get_pregnancy(db, cid, pregnancy_id)
    if not preg or preg["status"] != "ongoing":
        raise MaternityError("That pregnancy is not going on.")
    day = today if given_on in (None, "") else _date(given_on)
    if day > today:
        raise MaternityError("The date cannot be in the future.")
    if day.isoformat() < preg["booked_on"]:
        raise MaternityError("The date cannot be before the pregnancy was booked.")
    days = gestation(preg["edd"], day)
    if days < FROM_DAYS:
        raise MaternityError("SP is not given in the first trimester. The first dose can be from 13 weeks.")
    if days > 315:
        raise MaternityError("That date is past 45 weeks of pregnancy. Check the date.")
    if preg["on_cotrimoxazole"]:
        raise MaternityError("This woman is marked as on co-trimoxazole prophylaxis, so SP is not given.")
    for d in _kept(db, cid, pregnancy_id):
        other = date.fromisoformat(d["given_on"])
        if add_months(min(other, day), 1) > max(other, day):
            raise MaternityError("Doses must be at least one month apart.")
    did = db.execute("""INSERT INTO iptp_doses(clinic_id, patient_id, pregnancy_id, given_on, gestation_days, recorded_by) VALUES (?,?,?,?,?,?)""",
                     (cid, preg["patient_id"], pregnancy_id, day.isoformat(), days, user["id"])).lastrowid
    from .malaria import take_supply
    for move_id in take_supply(db, clinic, user, "sp", "IPTp"):      # 0.139: SP from stock when linked
        db.execute("INSERT INTO iptp_dose_moves(clinic_id, dose_id, move_id) VALUES (?,?,?)", (cid, did, move_id))
    audit.log(db, cid, user["id"], "iptp.dose", "pregnancy", pregnancy_id, "sp")
    return did


def strike(db, clinic, user, dose_id, reason, now=None, put_back=True):
    cid, today = clinic["id"], _today(clinic, now)
    row = db.execute("SELECT * FROM iptp_doses WHERE id = ? AND clinic_id = ?", (dose_id, cid)).fetchone() if _is_id(dose_id) else None
    if not row or row["void_reason"]:
        raise MaternityError("That dose was not found.")
    if row["recorded_by"] != user["id"] and not permissions.can_sign(user):
        raise MaternityError("Only the person who recorded it, a dentist or a manager can strike it out.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise MaternityError("Pick why it is struck out, from the list.")
    db.execute("UPDATE iptp_doses SET void_reason = ?, voided_at = ?, voided_by = ? WHERE id = ? AND clinic_id = ?",
               (reason, today.isoformat(), user["id"], dose_id, cid))
    if not isinstance(put_back, bool):
        raise MaternityError("Say whether the SP goes back into stock.")
    if put_back:
        from .malaria import MalariaError, put_back_move
        for m in db.execute("SELECT move_id FROM iptp_dose_moves WHERE clinic_id = ? AND dose_id = ?", (cid, dose_id)).fetchall():
            try:
                put_back_move(db, clinic, user, m["move_id"], "IPTp dose struck out")
            except MalariaError as exc:
                raise MaternityError(str(exc))
    audit.log(db, cid, user["id"], "iptp.strike", "pregnancy", row["pregnancy_id"], reason)


def status(db, cid, preg, today):
    """The doses of a pregnancy (newest first), how many stand, and whether a dose is due today, with the first day the next can be given."""
    doses = [dict(d) for d in db.execute("SELECT * FROM iptp_doses WHERE clinic_id = ? AND pregnancy_id = ? ORDER BY given_on DESC, id DESC",
                                         (cid, preg["id"]))]
    kept = [d for d in doses if not d["void_reason"]]
    edd = date.fromisoformat(preg["edd"])
    from_day = date.fromordinal(edd.toordinal() - 280 + FROM_DAYS)
    next_on = max(from_day, add_months(date.fromisoformat(kept[0]["given_on"]), 1)) if kept else from_day
    due = preg["status"] == "ongoing" and not preg["on_cotrimoxazole"] and next_on <= today
    return {"doses": doses, "count": len(kept), "next_on": None if preg["on_cotrimoxazole"] or preg["status"] != "ongoing" else next_on.isoformat(),
            "due": due, "on_cotrimoxazole": bool(preg["on_cotrimoxazole"])}


def counts(db, cid, start, end):
    """For the Mother and child summary: doses given in the dates, and women whose pregnancy ended with a delivery in the dates by how many
    standing doses they received (0, 1, 2, 3 or more)."""
    given = db.execute("SELECT COUNT(*) FROM iptp_doses WHERE clinic_id = ? AND void_reason = '' AND given_on BETWEEN ? AND ?", (cid, start, end)).fetchone()[0]
    by = {"0": 0, "1": 0, "2": 0, "3+": 0}
    for d in db.execute("SELECT pregnancy_id FROM deliveries WHERE clinic_id = ? AND substr(delivered_at, 1, 10) BETWEEN ? AND ?", (cid, start, end)).fetchall():
        n = db.execute("SELECT COUNT(*) FROM iptp_doses WHERE clinic_id = ? AND pregnancy_id = ? AND void_reason = ''", (cid, d["pregnancy_id"])).fetchone()[0]
        by["3+" if n >= 3 else str(n)] += 1
    return {"given": given, "by_doses": by}
