"""Repeat prescriptions (version 0.172), laid out like NHS England's electronic repeat dispensing.

A dentist or a manager authorises a written prescription as a repeat: a number of issues (2 to 13, the first being the prescription itself) at a
fixed interval (7 to 91 days, usually 28), covering at most a year. Controlled medicines cannot be put on a repeat: NHS England says repeat
dispensing should not be used for controlled drugs.

Before each later issue a clinician asks the person whether they still take each medicine and whether there is any reason not to supply it, and
ticks both. An issue that is not needed can leave medicines out. The medicines are checked again against the person's allergies and medicines;
a stop means the issue is not made and the repeat goes on hold for the prescriber. An issue is due one interval after the one before; it can be
made from seven days before its due day (the Spine sends the next issue seven days ahead), and earlier only with a reason, such as a holiday.
Each issue is a new prescription with its own items, so dispensing, stock and charges work as for any prescription and the rule of one live
dispense per item is kept.

A clinician can put a repeat on hold when there is a concern; only a dentist or a manager can take it off hold or cancel the rest of it.
Cancelling the authorising prescription cancels the rest of the repeat. No issue is made for a person who has died, or whose record is archived.
After the last issue the repeat is finished, and the pages say the person needs a new prescription."""
from datetime import date, timedelta

from . import audit, deaths, permissions
from . import prescriptions as RX
from .timeutil import now_local, parse_date

MIN_ISSUES, MAX_ISSUES = 2, 13
MIN_INTERVAL, MAX_INTERVAL = 7, 91
MAX_SPAN_DAYS = 366
EARLY_DAYS = 7
STATUS = {"active": "Active", "on_hold": "On hold", "finished": "Finished", "cancelled": "Cancelled"}


class RepeatError(Exception):
    pass


def _is_id(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _text(value, limit):
    return " ".join(str(value or "").split())[:limit]


def _today(clinic, now):
    return (now or now_local(clinic["timezone"])).date()


def _whole(raw, low, high, message):
    try:
        n = int(str(raw).strip())
    except (TypeError, ValueError):
        raise RepeatError(message)
    if not low <= n <= high:
        raise RepeatError(message)
    return n


def get(db, cid, series_id):
    if not _is_id(series_id):
        return None
    return db.execute("SELECT * FROM repeat_series WHERE id = ? AND clinic_id = ?", (series_id, cid)).fetchone()


def for_prescription(db, cid, rx_id):
    return db.execute("SELECT * FROM repeat_series WHERE clinic_id = ? AND prescription_id = ?", (cid, rx_id)).fetchone()


def issues(db, series_id):
    return db.execute("""SELECT i.*, u.display_name AS issued_by_name FROM repeat_issues i LEFT JOIN users u ON u.id = i.issued_by
                         WHERE i.series_id = ? ORDER BY i.issue_no""", (series_id,)).fetchall()


def due_on(series, issue_no):
    return parse_date(series["started_on"]) + timedelta(days=series["interval_days"] * (issue_no - 1))


def next_issue(db, series):
    """(number, due day, earliest day) of the next issue, or None when every issue is made."""
    done = db.execute("SELECT COALESCE(MAX(issue_no), 0) AS n FROM repeat_issues WHERE series_id = ?", (series["id"],)).fetchone()["n"]
    n = done + 1
    if n > series["issues"]:
        return None
    due = due_on(series, n)
    return n, due, due - timedelta(days=EARLY_DAYS)


def authorise(db, clinic, user, rx_id, issues_total, interval_days, now=None):
    """Make a written prescription the first issue of a repeat. Returns the repeat's id."""
    cid = clinic["id"]
    if not permissions.can_sign(user):
        raise RepeatError("Only a dentist or a manager can authorise a repeat.")
    rx = RX.get(db, cid, rx_id) if _is_id(rx_id) else None
    if not rx:
        raise RepeatError("That prescription was not found.")
    if rx["status"] != "issued":
        raise RepeatError("A cancelled prescription cannot be repeated.")
    if db.execute("SELECT 1 FROM repeat_issues WHERE clinic_id = ? AND prescription_id = ?", (cid, rx_id)).fetchone():
        raise RepeatError("This prescription is already part of a repeat.")
    items = RX.items(db, rx_id)
    if any(it["controlled"] for it in items):
        raise RepeatError("A prescription with a controlled medicine cannot be put on a repeat.")
    n = _whole(issues_total, MIN_ISSUES, MAX_ISSUES, "Give the number of issues as a whole number from 2 to 13.")
    gap = _whole(interval_days, MIN_INTERVAL, MAX_INTERVAL, "Give the days between issues as a whole number from 7 to 91.")
    if n * gap > MAX_SPAN_DAYS:
        raise RepeatError("A repeat can cover at most a year. Give fewer issues or fewer days between them.")
    if not db.execute("SELECT 1 FROM patients WHERE id = ? AND clinic_id = ? AND status = 'active'", (rx["patient_id"], cid)).fetchone():
        raise RepeatError("That patient was not found, or is archived.")
    if deaths.died(db, cid, rx["patient_id"]):
        raise RepeatError("This person has died. No repeat is made.")
    sid = db.execute("""INSERT INTO repeat_series(clinic_id, patient_id, prescription_id, issues, interval_days, started_on, authorised_by)
                        VALUES (?,?,?,?,?,?,?)""", (cid, rx["patient_id"], rx_id, n, gap, rx["issued_on"], user["id"])).lastrowid
    db.execute("""INSERT INTO repeat_issues(clinic_id, series_id, issue_no, due_on, prescription_id, still_taking, no_concerns, issued_by)
                  VALUES (?,?,1,?,?,1,1,?)""", (cid, sid, rx["issued_on"], rx_id, user["id"]))
    audit.log(db, cid, user["id"], "repeat.authorise", "patient", rx["patient_id"], f"repeat {sid}: {n} issues, every {gap} days")
    return sid


def issue(db, clinic, user, series_id, still_taking, no_concerns, item_ids=None, early_reason=None, now=None):
    """Make the next issue as a new prescription. item_ids: the authorising prescription's items to supply this time (None means all)."""
    cid = clinic["id"]
    if not permissions.can_clinical(user):
        raise RepeatError("Only clinical staff can make a repeat issue.")
    s = get(db, cid, series_id)
    if not s:
        raise RepeatError("That repeat was not found.")
    if s["status"] == "on_hold":
        raise RepeatError("This repeat is on hold until the prescriber looks at it.")
    if s["status"] != "active":
        raise RepeatError("This repeat has ended. The person needs a new prescription.")
    rx = RX.get(db, cid, s["prescription_id"])
    if rx["status"] != "issued":
        raise RepeatError("The authorising prescription was cancelled.")
    if not db.execute("SELECT 1 FROM patients WHERE id = ? AND clinic_id = ? AND status = 'active'", (s["patient_id"], cid)).fetchone():
        raise RepeatError("That patient was not found, or is archived.")
    if deaths.died(db, cid, s["patient_id"]):
        raise RepeatError("This person has died. No issue is made.")
    nxt = next_issue(db, s)
    if not nxt:
        raise RepeatError("Every issue of this repeat is made. The person needs a new prescription.")
    n, due, earliest = nxt
    today = _today(clinic, now)
    early_reason = _text(early_reason, 200)
    if today < earliest and not early_reason:
        raise RepeatError("This issue is not due yet. Say why it is needed early, or wait.")
    if not (still_taking is True and no_concerns is True):
        raise RepeatError("Ask the person both questions and tick both. If a medicine is no longer taken, or there is a concern, put the repeat on hold for the prescriber.")
    all_items = RX.items(db, rx["id"])
    if item_ids is None:
        chosen = list(all_items)
    else:
        wanted = set(item_ids)
        known = {it["id"] for it in all_items}
        if not wanted <= known:
            raise RepeatError("Pick medicines from this prescription.")
        chosen = [it for it in all_items if it["id"] in wanted]
    if not chosen:
        raise RepeatError("Pick at least one medicine for this issue.")
    drugs = []
    for it in chosen:
        d = RX.get_drug(db, cid, it["drug_id"])
        if not d or not d["active"]:
            raise RepeatError("A medicine on this issue is no longer on the clinic's medicines list. Put the repeat on hold for the prescriber.")
        if d["controlled"]:
            raise RepeatError("A medicine on this issue is now a controlled medicine. Put the repeat on hold for the prescriber.")
        drugs.append(d)
    if any(w["level"] == "stop" for w in RX.checks(db, cid, s["patient_id"], drugs)):
        raise RepeatError("A safety check stops this issue. Put the repeat on hold for the prescriber.")
    new_rx = db.execute("""INSERT INTO prescriptions(clinic_id, patient_id, provider_id, appointment_id, issued_on, notes, created_by)
                           VALUES (?,?,?,?,?,?,?)""",
                        (cid, s["patient_id"], rx["provider_id"], None, today.isoformat(), rx["notes"], user["id"])).lastrowid
    for it in chosen:
        db.execute("""INSERT INTO prescription_items(clinic_id, prescription_id, drug_id, name, strength, form, dose, days, quantity, controlled)
                      VALUES (?,?,?,?,?,?,?,?,?,?)""",
                   (cid, new_rx, it["drug_id"], it["name"], it["strength"], it["form"], it["dose"], it["days"], it["quantity"], it["controlled"]))
    db.execute("""INSERT INTO repeat_issues(clinic_id, series_id, issue_no, due_on, prescription_id, still_taking, no_concerns, early_reason,
                                            left_out, issued_by) VALUES (?,?,?,?,?,1,1,?,?,?)""",
               (cid, s["id"], n, due.isoformat(), new_rx, early_reason, len(all_items) - len(chosen), user["id"]))
    if n == s["issues"]:
        db.execute("UPDATE repeat_series SET status = 'finished', ended_at = datetime('now') WHERE id = ?", (s["id"],))
    audit.log(db, cid, user["id"], "repeat.issue", "patient", s["patient_id"], f"repeat {s['id']}: issue {n} of {s['issues']}"
              + (", early" if early_reason else ""))
    return new_rx


def hold(db, clinic, user, series_id, reason):
    cid = clinic["id"]
    if not permissions.can_clinical(user):
        raise RepeatError("Only clinical staff can put a repeat on hold.")
    s = get(db, cid, series_id)
    if not s:
        raise RepeatError("That repeat was not found.")
    if s["status"] != "active":
        raise RepeatError("Only an active repeat can be put on hold.")
    reason = _text(reason, 200)
    if not reason:
        raise RepeatError("Say what the prescriber needs to look at.")
    db.execute("UPDATE repeat_series SET status = 'on_hold', hold_reason = ? WHERE id = ?", (reason, s["id"]))
    audit.log(db, cid, user["id"], "repeat.hold", "patient", s["patient_id"], f"repeat {s['id']}")


def resume(db, clinic, user, series_id):
    cid = clinic["id"]
    if not permissions.can_sign(user):
        raise RepeatError("Only a dentist or a manager can take a repeat off hold.")
    s = get(db, cid, series_id)
    if not s:
        raise RepeatError("That repeat was not found.")
    if s["status"] != "on_hold":
        raise RepeatError("This repeat is not on hold.")
    db.execute("UPDATE repeat_series SET status = 'active', hold_reason = '' WHERE id = ?", (s["id"],))
    audit.log(db, cid, user["id"], "repeat.resume", "patient", s["patient_id"], f"repeat {s['id']}")


def cancel(db, clinic, user, series_id, reason):
    cid = clinic["id"]
    if not permissions.can_sign(user):
        raise RepeatError("Only a dentist or a manager can cancel a repeat.")
    s = get(db, cid, series_id)
    if not s:
        raise RepeatError("That repeat was not found.")
    if s["status"] not in ("active", "on_hold"):
        raise RepeatError("This repeat has already ended.")
    reason = _text(reason, 200)
    if not reason:
        raise RepeatError("Say why the rest of the repeat is cancelled.")
    db.execute("""UPDATE repeat_series SET status = 'cancelled', hold_reason = '', ended_by = ?, ended_at = datetime('now'), end_reason = ? WHERE id = ?""",
               (user["id"], reason, s["id"]))
    audit.log(db, cid, user["id"], "repeat.cancel", "patient", s["patient_id"], f"repeat {s['id']}")


def end_prescription(db, clinic, user_id, rx_id):
    """Called when a prescription is cancelled: the repeat it authorises ends with it."""
    db.execute("""UPDATE repeat_series SET status = 'cancelled', hold_reason = '', ended_by = ?, ended_at = datetime('now'),
                  end_reason = 'The prescription was cancelled.' WHERE clinic_id = ? AND prescription_id = ? AND status IN ('active','on_hold')""",
               (user_id, clinic["id"], rx_id))


def _view(db, s, today):
    nxt = next_issue(db, s) if s["status"] in ("active", "on_hold") else None
    return {"s": s, "next": nxt, "done": len(issues(db, s["id"])),
            "ready": bool(nxt and s["status"] == "active" and today >= nxt[2]),
            "overdue": bool(nxt and s["status"] == "active" and today > nxt[1]),
            "last": s["status"] == "finished"}


def for_patient(db, clinic, pid, now=None):
    today = _today(clinic, now)
    rows = db.execute("SELECT * FROM repeat_series WHERE clinic_id = ? AND patient_id = ? ORDER BY id DESC", (clinic["id"], pid)).fetchall()
    return [_view(db, s, today) for s in rows]


def due(db, clinic, now=None):
    """Active repeats whose next issue can be made today, and those on hold, oldest due first."""
    today = _today(clinic, now)
    rows = db.execute("""SELECT s.*, p.first_name, p.last_name FROM repeat_series s JOIN patients p ON p.id = s.patient_id AND p.clinic_id = s.clinic_id
                         WHERE s.clinic_id = ? AND s.status IN ('active','on_hold') AND p.status = 'active'""", (clinic["id"],)).fetchall()
    out = [v for v in (_view(db, s, today) for s in rows) if v["ready"] or v["s"]["status"] == "on_hold"]
    out.sort(key=lambda v: (v["s"]["status"] != "on_hold", v["next"][1] if v["next"] else date.max, v["s"]["id"]))
    return out
