"""Outbreak watch (version 0.200).

Two or more people on one ward with the same infection within a few days may be an outbreak, and the infection prevention team should look
at once. A manager sets the rule: how many new alerts of one condition on one ward, within how many days, make a possible outbreak. No numbers
are built in: the rule is set by each hospital's own policy. Without a rule, nothing is flagged.

The watch looks at the infection alerts (0.193) identified in the last so many days, up to today. An alert counts on the ward of the bed the
person was in on the day it was identified (the latest bed stay on that day). Alerts with no bed that day, and struck-out alerts, are left
out. Cleared alerts still count, because they were new in that window. Each possible outbreak lists its people with the bed, the day the
infection was identified, how it is known and whether it began in hospital (identified on or after the third day of the stay, the day of
arrival being day 1, as NHSN counts it).

Nothing is stored but the rule. The audit trail says the rule changed, with the numbers, never anything typed."""
from datetime import timedelta

from . import audit
from .billing import _begin
from .timeutil import now_local, parse_date, parse_dt

MIN_CASES, MAX_CASES, MAX_DAYS = 2, 50, 90


class OutbreakError(Exception):
    pass


def _whole(text, low, high):
    text = text.strip() if isinstance(text, str) else None
    if text is None or not (text.isascii() and text.isdigit()) or not low <= int(text) <= high:
        return None
    return int(text)


def set_rule(db, clinic, user, cases, days, now=None):
    """How many new alerts of one condition on one ward, within how many days. Both blank takes the rule off."""
    cid = clinic["id"]
    if not user or user["role"] != "manager":
        raise OutbreakError("Only a manager can set the outbreak rule.")
    if all(isinstance(x, str) and not x.strip() for x in (cases, days)):
        _begin(db)
        db.execute("DELETE FROM outbreak_rules WHERE clinic_id = ?", (cid,))
        audit.log(db, cid, user["id"], "outbreak.rule", "clinic", cid, "none")
        return
    n, d = _whole(cases, MIN_CASES, MAX_CASES), _whole(days, 1, MAX_DAYS)
    if n is None:
        raise OutbreakError("Give the number of people as a whole number from 2 to 50.")
    if d is None:
        raise OutbreakError("Give the days as a whole number from 1 to 90.")
    _begin(db)
    db.execute("""INSERT INTO outbreak_rules(clinic_id, cases, days) VALUES (?,?,?)
                  ON CONFLICT(clinic_id) DO UPDATE SET cases = excluded.cases, days = excluded.days""", (cid, n, d))
    audit.log(db, cid, user["id"], "outbreak.rule", "clinic", cid, "%d/%d" % (n, d))


def rule(db, cid):
    row = db.execute("SELECT cases, days FROM outbreak_rules WHERE clinic_id = ?", (cid,)).fetchone()
    return {"cases": row["cases"], "days": row["days"]} if row else None


def _bed_on(db, visit_id, day):
    """The ward and bed of the latest bed stay of the visit on that day, or None."""
    return db.execute("""SELECT w.id AS ward_id, w.name AS ward, b.label AS bed FROM bed_stays s JOIN beds b ON b.id = s.bed_id
                         JOIN wards w ON w.id = b.ward_id
                         WHERE s.visit_id = ? AND substr(s.started_at, 1, 10) <= ? AND (s.ended_at IS NULL OR substr(s.ended_at, 1, 10) >= ?)
                         ORDER BY s.started_at DESC, s.id DESC LIMIT 1""", (visit_id, day, day)).fetchone()


def watch(db, clinic, now=None):
    """The possible outbreaks now: for each condition and ward with at least the rule's number of people in the rule's days."""
    cid = clinic["id"]
    now = now or now_local(clinic["timezone"])
    r = rule(db, cid)
    if not r:
        return {"rule": None, "first": None, "last": None, "clusters": [], "no_bed": 0}
    last = now.date()
    first = last - timedelta(days=r["days"] - 1)
    rows = db.execute("""SELECT a.*, c.name AS condition, p.first_name, p.last_name, v.arrived_at FROM infection_alerts a
                         JOIN infection_conditions c ON c.id = a.condition_id JOIN patients p ON p.id = a.patient_id
                         LEFT JOIN visits v ON v.id = a.visit_id
                         WHERE a.clinic_id = ? AND a.void_reason = '' AND a.identified_on BETWEEN ? AND ?
                         ORDER BY a.identified_on, a.id""", (cid, first.isoformat(), last.isoformat())).fetchall()
    groups, no_bed = {}, 0
    for a in rows:
        place = _bed_on(db, a["visit_id"], a["identified_on"]) if a["visit_id"] else None
        if not place:
            no_bed += 1
            continue
        onset = bool(a["arrived_at"]) and parse_date(a["identified_on"]) >= parse_dt(a["arrived_at"]).date() + timedelta(days=2)
        g = groups.setdefault((a["condition_id"], place["ward_id"]), {"condition_id": a["condition_id"], "condition": a["condition"],
                                                                       "ward_id": place["ward_id"], "ward": place["ward"], "people": []})
        g["people"].append({"alert_id": a["id"], "patient_id": a["patient_id"], "first_name": a["first_name"], "last_name": a["last_name"],
                            "bed": place["bed"], "identified_on": a["identified_on"], "source": a["source"], "hospital_onset": onset})
    clusters = [g for g in groups.values() if len({p["patient_id"] for p in g["people"]}) >= r["cases"]]
    for g in clusters:
        g["count"] = len({p["patient_id"] for p in g["people"]})
    clusters.sort(key=lambda g: (-g["count"], g["condition"].lower(), g["ward"].lower()))
    return {"rule": r, "first": first.isoformat(), "last": last.isoformat(), "clusters": clusters, "no_bed": no_bed}
