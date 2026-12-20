"""Postpartum haemorrhage: early detection and the first response bundle (version 0.149).

WHO, FIGO and ICM's consolidated guidelines on postpartum haemorrhage (5 October 2025) ask teams to measure blood loss with calibrated drapes and to
act when the loss reaches 300 mL and any vital sign is abnormal, with the MOTIVE bundle: Massage of the uterus, Oxytocic drugs, Tranexamic acid,
Intravenous fluids, Vaginal and genital tract examination, and Escalation of care if bleeding persists. The E-MOTIVE trial (Gallos and others, New
England Journal of Medicine, 2023), which led to the guideline, started the bundle at a measured loss of 500 mL or more, at 300 mL or more with one
abnormal observation, or on the clinician's judgement, and counted a loss of 1000 mL or more after a vaginal birth as severe.

Here each blood loss reading after a birth is kept with how it was measured and whether an observation was abnormal. The first reading that meets
a trigger opens an episode at its time, unless one is already open; a clinician can also open one on judgement. The time each part of the bundle
is given is recorded once, and the episode is closed with the outcome and the final measured loss. The board shows open episodes with the parts not
yet given. The guidelines set no minute target for the bundle, so none is enforced; the minutes since recognition are shown."""
from datetime import timedelta

from . import audit, permissions
from .deaths import _is_id
from .maternity import MaternityError, STRIKE_REASONS
from .timeutil import now_local, parse_dt, to_str

METHODS = {"drape": "Calibrated drape", "weighed": "Weighed pads and swabs", "visual": "Visual estimate"}
TRIGGERS = {"500": "Blood loss of 500 mL or more", "300_abnormal": "300 mL or more with an abnormal observation", "judgement": "Clinical judgement"}
ELEMENTS = {"massage": "Massage of the uterus", "oxytocic": "Oxytocic drug", "tranexamic": "Tranexamic acid", "fluids": "Intravenous fluids",
            "examination": "Examination of the vagina and genital tract", "escalation": "Escalation of care"}
CORE = ("massage", "oxytocic", "tranexamic", "fluids", "examination")
OUTCOMES = {"controlled": "Bleeding controlled", "referred": "Referred to another facility", "surgery": "Taken to theatre", "died": "Died"}
SEVERE_ML = 1000
TIME_HELP = "Give the time as 2026-12-31 14:30."
WINDOW_HOURS = 24


def _now(clinic, now):
    return (now or now_local(clinic["timezone"])).replace(second=0, microsecond=0)


def _time(text, now):
    if text in (None, ""):
        return now
    text = text.strip().replace("T", " ") if isinstance(text, str) else ""
    try:
        when = parse_dt(text)
    except ValueError:
        raise MaternityError(TIME_HELP)
    if to_str(when) != text:
        raise MaternityError(TIME_HELP)
    if when > now:
        raise MaternityError("The time cannot be in the future.")
    return when


def _delivery(db, cid, delivery_id):
    row = db.execute("SELECT * FROM deliveries WHERE id = ? AND clinic_id = ?", (delivery_id, cid)).fetchone() if _is_id(delivery_id) else None
    if not row:
        raise MaternityError("That birth was not found.")
    return row


def _after_birth(d, when):
    born = parse_dt(d["delivered_at"][:16])
    if when < born:
        raise MaternityError("The time cannot be before the birth.")
    if when > born + timedelta(hours=WINDOW_HOURS):
        raise MaternityError("Record blood loss in the 24 hours after the birth.")


def _open(db, cid, delivery_id):
    return db.execute("SELECT * FROM pph_episodes WHERE clinic_id = ? AND delivery_id = ? AND void_reason = ''", (cid, delivery_id)).fetchone()


def trigger_of(loss_ml, abnormal):
    if loss_ml >= 500:
        return "500"
    if loss_ml >= 300 and abnormal:
        return "300_abnormal"
    return None


def record_loss(db, clinic, user, delivery_id, loss_ml, method, abnormal=False, taken_at=None, now=None):
    """Record a measured blood loss (the total so far). Returns (reading id, episode id or None); opens an episode when a trigger is met and none
    is standing."""
    cid, at = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise MaternityError("Only clinical staff can record blood loss.")
    d = _delivery(db, cid, delivery_id)
    if not _is_id(loss_ml) or not 0 <= loss_ml <= 10000:
        raise MaternityError("Give the blood loss in millilitres, from 0 to 10000.")
    if not isinstance(method, str) or method not in METHODS:
        raise MaternityError("Pick how the blood loss was measured, from the list.")
    if abnormal not in (True, False):
        raise MaternityError("Say whether an observation was abnormal.")
    when = _time(taken_at, at)
    _after_birth(d, when)
    rid = db.execute("INSERT INTO pph_losses(clinic_id, delivery_id, taken_at, loss_ml, method, abnormal, recorded_by) VALUES (?,?,?,?,?,?,?)",
                     (cid, delivery_id, to_str(when), loss_ml, method, 1 if abnormal else 0, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "pph.loss", "pph_loss", rid, "")
    kind = trigger_of(loss_ml, abnormal)
    eid = None
    if kind and not _open(db, cid, delivery_id):
        eid = _start(db, cid, user, d, when, kind)
    return rid, eid


def _start(db, cid, user, d, when, kind):
    eid = db.execute("INSERT INTO pph_episodes(clinic_id, delivery_id, patient_id, recognised_at, trigger_kind, recorded_by) VALUES (?,?,?,?,?,?)",
                     (cid, d["id"], d["patient_id"], to_str(when), kind, user["id"])).lastrowid
    audit.log(db, cid, user["id"], "pph.recognise", "pph_episode", eid, kind)
    return eid


def open_on_judgement(db, clinic, user, delivery_id, at_text=None, now=None):
    """A clinician starts the bundle on judgement, before a loss threshold is reached."""
    cid, at = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise MaternityError("Only clinical staff can start the bundle.")
    d = _delivery(db, cid, delivery_id)
    when = _time(at_text, at)
    _after_birth(d, when)
    if _open(db, cid, delivery_id):
        raise MaternityError("A haemorrhage is already recorded for this birth.")
    return _start(db, cid, user, d, when, "judgement")


def _episode(db, cid, eid):
    row = db.execute("SELECT * FROM pph_episodes WHERE id = ? AND clinic_id = ?", (eid, cid)).fetchone() if _is_id(eid) else None
    if not row or row["void_reason"]:
        raise MaternityError("That haemorrhage record was not found.")
    return row


def give(db, clinic, user, eid, element, at_text=None, now=None):
    """Record the time one part of the bundle was given."""
    cid, at = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise MaternityError("Only clinical staff can record the bundle.")
    row = _episode(db, cid, eid)
    if row["closed_at"]:
        raise MaternityError("This haemorrhage record is closed.")
    if not isinstance(element, str) or element not in ELEMENTS:
        raise MaternityError("Pick the part of the bundle, from the list.")
    if row[element + "_at"]:
        raise MaternityError("That part of the bundle is already recorded.")
    when = _time(at_text, at)
    if when < parse_dt(row["recognised_at"]):
        raise MaternityError("The time cannot be before the haemorrhage was recognised.")
    db.execute(f"UPDATE pph_episodes SET {element}_at = ? WHERE id = ? AND clinic_id = ?", (to_str(when), eid, cid))
    audit.log(db, cid, user["id"], "pph.give", "pph_episode", eid, element)


def close(db, clinic, user, eid, outcome, final_loss_ml, at_text=None, now=None):
    cid, at = clinic["id"], _now(clinic, now)
    if not permissions.can_clinical(user):
        raise MaternityError("Only clinical staff can close a haemorrhage record.")
    row = _episode(db, cid, eid)
    if row["closed_at"]:
        raise MaternityError("This haemorrhage record is closed.")
    if not isinstance(outcome, str) or outcome not in OUTCOMES:
        raise MaternityError("Pick the outcome, from the list.")
    if not _is_id(final_loss_ml) or not 0 <= final_loss_ml <= 10000:
        raise MaternityError("Give the blood loss in millilitres, from 0 to 10000.")
    most = db.execute("SELECT MAX(loss_ml) FROM pph_losses WHERE clinic_id = ? AND delivery_id = ? AND void_reason = ''", (cid, row["delivery_id"])).fetchone()[0]
    if most is not None and final_loss_ml < most:
        raise MaternityError("The final loss cannot be less than a loss already measured.")
    when = _time(at_text, at)
    if when < parse_dt(row["recognised_at"]):
        raise MaternityError("The time cannot be before the haemorrhage was recognised.")
    db.execute("UPDATE pph_episodes SET closed_at = ?, outcome = ?, final_loss_ml = ? WHERE id = ? AND clinic_id = ?", (to_str(when), outcome, final_loss_ml, eid, cid))
    audit.log(db, cid, user["id"], "pph.close", "pph_episode", eid, outcome)


def strike(db, clinic, user, eid, reason, now=None):
    cid, at = clinic["id"], _now(clinic, now)
    if not permissions.can_sign(user):
        raise MaternityError("Only a dentist or a manager can strike out a haemorrhage record.")
    _episode(db, cid, eid)
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise MaternityError("Pick why it is struck out, from the list.")
    db.execute("UPDATE pph_episodes SET void_reason = ?, voided_at = ? WHERE id = ? AND clinic_id = ?", (reason, at.date().isoformat(), eid, cid))
    audit.log(db, cid, user["id"], "pph.strike", "pph_episode", eid, reason)


def strike_loss(db, clinic, user, reading_id, reason, now=None):
    cid, at = clinic["id"], _now(clinic, now)
    if not permissions.can_sign(user):
        raise MaternityError("Only a dentist or a manager can strike out a blood loss reading.")
    row = db.execute("SELECT * FROM pph_losses WHERE id = ? AND clinic_id = ?", (reading_id, cid)).fetchone() if _is_id(reading_id) else None
    if not row or row["void_reason"]:
        raise MaternityError("That reading was not found.")
    if not isinstance(reason, str) or reason not in STRIKE_REASONS:
        raise MaternityError("Pick why it is struck out, from the list.")
    db.execute("UPDATE pph_losses SET void_reason = ?, voided_at = ? WHERE id = ? AND clinic_id = ?", (reason, at.date().isoformat(), reading_id, cid))
    audit.log(db, cid, user["id"], "pph.loss_strike", "pph_loss", reading_id, reason)


def _show(e, at):
    e = dict(e)
    start = parse_dt(e["recognised_at"])
    e["given"] = {k: e[k + "_at"] for k in ELEMENTS if e[k + "_at"]}
    e["missing"] = [k for k in CORE if not e[k + "_at"]]
    e["minutes"] = {k: int((parse_dt(v) - start).total_seconds() // 60) for k, v in e["given"].items()}
    e["since"] = int(((parse_dt(e["closed_at"]) if e["closed_at"] else at) - start).total_seconds() // 60)
    e["severe"] = e["final_loss_ml"] is not None and e["final_loss_ml"] >= SEVERE_ML
    return e


def for_delivery(db, clinic, delivery_id, now=None):
    cid, at = clinic["id"], _now(clinic, now)
    d = _delivery(db, cid, delivery_id)
    losses = [dict(r) for r in db.execute("SELECT * FROM pph_losses WHERE clinic_id = ? AND delivery_id = ? ORDER BY taken_at, id", (cid, delivery_id))]
    eps = [_show(e, at) for e in db.execute("SELECT * FROM pph_episodes WHERE clinic_id = ? AND delivery_id = ? ORDER BY (void_reason = '') DESC, id DESC",
                                            (cid, delivery_id))]
    standing = [e for e in eps if not e["void_reason"]]
    return {"delivery": dict(d), "losses": losses, "episodes": eps, "standing": standing[0] if standing else None}


def board(db, clinic, now=None):
    """Open haemorrhage records, oldest first, with the minutes since recognition and the core parts of the bundle not yet given."""
    cid, at = clinic["id"], _now(clinic, now)
    rows = db.execute("""SELECT e.*, p.first_name, p.last_name FROM pph_episodes e JOIN patients p ON p.id = e.patient_id AND p.clinic_id = e.clinic_id
                         WHERE e.clinic_id = ? AND e.void_reason = '' AND e.closed_at IS NULL ORDER BY e.recognised_at, e.id""", (cid,))
    return [dict(_show(e, at), name=f"{e['first_name']} {e['last_name']}") for e in rows]


def report(db, clinic, start, end):
    """Births between two dates (at most two years apart): how many had blood loss measured with a drape, haemorrhages recognised, how many got all
    five core parts of the bundle, the median minutes to tranexamic acid, and severe losses (1000 mL or more)."""
    from .timeutil import parse_date
    try:
        first, last = parse_date(start), parse_date(end)
    except (TypeError, ValueError):
        raise MaternityError("Give both dates as 2026-12-31.")
    if last < first:
        raise MaternityError("The end date must not be before the start date.")
    if (last - first).days > 731:
        raise MaternityError("Pick at most two years.")
    cid = clinic["id"]
    span = (first.isoformat(), (last + timedelta(days=1)).isoformat())
    births = db.execute("SELECT COUNT(*) FROM deliveries WHERE clinic_id = ? AND delivered_at >= ? AND delivered_at < ?", (cid,) + span).fetchone()[0]
    drape = db.execute("""SELECT COUNT(DISTINCT d.id) FROM deliveries d JOIN pph_losses l ON l.delivery_id = d.id AND l.clinic_id = d.clinic_id
                          WHERE d.clinic_id = ? AND d.delivered_at >= ? AND d.delivered_at < ? AND l.method = 'drape' AND l.void_reason = ''""", (cid,) + span).fetchone()[0]
    eps = [_show(e, parse_dt(e["recognised_at"])) for e in db.execute(
        """SELECT e.* FROM pph_episodes e JOIN deliveries d ON d.id = e.delivery_id AND d.clinic_id = e.clinic_id
           WHERE e.clinic_id = ? AND e.void_reason = '' AND d.delivered_at >= ? AND d.delivered_at < ?""", (cid,) + span)]
    txa = sorted(e["minutes"]["tranexamic"] for e in eps if "tranexamic" in e["minutes"])
    median = None
    if txa:
        mid = len(txa) // 2
        median = txa[mid] if len(txa) % 2 else (txa[mid - 1] + txa[mid]) / 2
    return {"births": births, "drape": drape, "episodes": len(eps), "triggers": {k: sum(1 for e in eps if e["trigger_kind"] == k) for k in TRIGGERS},
            "bundle_complete": sum(1 for e in eps if not e["missing"]), "median_txa": median, "severe": sum(1 for e in eps if e["severe"]),
            "open": sum(1 for e in eps if not e["closed_at"])}
