"""The maternal and child health summary (version 0.122). One page of figures for any dates, of the kind a clinic copies into a district or national
monthly return: antenatal bookings and contacts, deliveries and births, postnatal checks, newborn checks, and immunisation doses given by vaccine.
It counts what was recorded here; it does not send anything to a national system. Struck-out records never count.

The definitions are written next to each figure so that a person copying them knows what was counted:
- An early booking is a pregnancy booked in the dates whose first standing contact was at 12 weeks and 6 days or less.
- Four or more contacts counts pregnancies ended in the dates (with a delivery) that had at least four standing antenatal contacts.
- A postnatal check within 3 days counts deliveries in the dates whose mother had a standing check on day 0 to 3 after birth."""
from datetime import date

from .childwelfare import counts as cwc_counts
from .iptp import counts as iptp_counts
from .familyplanning import METHODS as FP_METHODS, method_mix
from .maternity import MaternityError, _date, births_report

MAX_DAYS = 366
EARLY_DAYS = 12 * 7 + 6


def report(db, clinic, start, end):
    cid = clinic["id"]
    first, last = _date(start), _date(end)
    if first > last:
        raise MaternityError("The first date comes after the last.")
    if (last - first).days + 1 > MAX_DAYS:
        raise MaternityError("Pick at most 366 days.")
    a, b = first.isoformat(), last.isoformat()
    booked = db.execute("SELECT id FROM pregnancies WHERE clinic_id = ? AND booked_on BETWEEN ? AND ?", (cid, a, b)).fetchall()
    early = 0
    for g in booked:
        r = db.execute("SELECT MIN(gestation_days) FROM anc_contacts WHERE clinic_id = ? AND pregnancy_id = ? AND void_reason = ''", (cid, g["id"])).fetchone()
        if r[0] is not None and r[0] <= EARLY_DAYS:
            early += 1
    contacts = db.execute("SELECT COUNT(*) FROM anc_contacts WHERE clinic_id = ? AND void_reason = '' AND seen_on BETWEEN ? AND ?", (cid, a, b)).fetchone()[0]
    births = births_report(db, clinic, a, b)
    deliveries = db.execute("SELECT id, pregnancy_id FROM deliveries WHERE clinic_id = ? AND substr(delivered_at, 1, 10) BETWEEN ? AND ?", (cid, a, b)).fetchall()
    four_plus = sum(1 for d in deliveries if db.execute("SELECT COUNT(*) FROM anc_contacts WHERE clinic_id = ? AND pregnancy_id = ? AND void_reason = ''",
                                                           (cid, d["pregnancy_id"])).fetchone()[0] >= 4)
    pnc3 = sum(1 for d in deliveries if db.execute("""SELECT 1 FROM postnatal_contacts WHERE clinic_id = ? AND delivery_id = ? AND void_reason = ''
                                                       AND day_after_birth <= 3""", (cid, d["id"])).fetchone())
    pnc_checks = db.execute("SELECT COUNT(*) FROM postnatal_contacts WHERE clinic_id = ? AND void_reason = '' AND seen_on BETWEEN ? AND ?", (cid, a, b)).fetchone()[0]
    nb = db.execute("""SELECT COUNT(*), COUNT(DISTINCT patient_id) FROM newborn_checks WHERE clinic_id = ? AND void_reason = '' AND seen_on BETWEEN ? AND ?""",
                    (cid, a, b)).fetchone()
    doses = [dict(r) for r in db.execute("""SELECT v.vaccine, v.dose_label, v.due_age_days, COUNT(*) AS given FROM immunisations i
                                            JOIN vaccine_doses v ON v.id = i.dose_id AND v.clinic_id = i.clinic_id
                                            WHERE i.clinic_id = ? AND i.void_reason = '' AND i.given_on BETWEEN ? AND ?
                                            GROUP BY v.id, v.vaccine, v.dose_label, v.due_age_days
                                            ORDER BY v.due_age_days, lower(v.vaccine), lower(v.dose_label)""", (cid, a, b)).fetchall()]
    pct = lambda x, y: round(x * 100.0 / y, 1) if y else None
    nd = len(deliveries)
    return {"start": a, "end": b,
            "anc": {"booked": len(booked), "early": early, "early_pct": pct(early, len(booked)), "contacts": contacts},
            "births": births, "four_plus": four_plus, "four_plus_pct": pct(four_plus, nd),
            "pnc": {"within_3_days": pnc3, "within_3_days_pct": pct(pnc3, nd), "checks": pnc_checks},
            "newborn": {"checks": nb[0], "babies": nb[1]},
            "doses": doses, "doses_total": sum(d["given"] for d in doses), "fp": method_mix(db, cid, a, b), "cwc": cwc_counts(db, cid, a, b), "iptp": iptp_counts(db, cid, a, b)}
