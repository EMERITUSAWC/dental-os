"""Lines and catheters pages (version 0.194): the devices board with the report, the devices of a visit, a person's devices, and how often
each kind is reviewed. Clinical staff only; a manager sets the review hours, a dentist or a manager strikes out a record."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import deviceinfections as DI, devices as D, patients as P
from .services.timeutil import now_local

bp = Blueprint("devices", __name__)


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except (D.DeviceError, DI.InfectionError) as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _words():
    return {"kinds": D.KINDS, "removal_reasons": D.REMOVAL_REASONS, "strike_reasons": D.STRIKE_REASONS, "status_words": D.STATUS_WORDS,
            "events": DI.EVENTS, "device_event": DI.DEVICE_EVENT, "infection_strike_reasons": DI.STRIKE_REASONS}


def _at():
    return (request.form.get("at") or "").strip() or None


@bp.get("/devices")
@clinical_required
def board():
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start = (request.args.get("start") or today.replace(day=1).isoformat()).strip()
    end = (request.args.get("end") or today.isoformat()).strip()
    try:
        rep = D.report(db, g.clinic, start, end)
        rates = DI.report(db, g.clinic, start, end)
    except (D.DeviceError, DI.InfectionError) as exc:
        flash(str(exc), "error")
        rep = rates = None
    return render_template("devices_board.html", rows=D.board(db, g.clinic), rep=rep, rates=rates, start=start, end=end,
                           hours=D.review_hours(db, g.clinic["id"]), **_words())


@bp.post("/devices/hours")
@clinical_required
def hours():
    f = request.form
    return _do(lambda: D.set_review_hours(get_db(), g.clinic, g.user, f.get("kind"), f.get("hours", "")), "The review time is saved.",
               url_for("devices.board"))


@bp.route("/devices/visit/<int:vid>", methods=["GET", "POST"])
@clinical_required
def visit(vid):
    db = get_db()
    v = db.execute("SELECT * FROM visits WHERE id = ? AND clinic_id = ?", (vid, g.clinic["id"])).fetchone()
    if not v:
        abort(404)
    if request.method == "POST":
        f = request.form
        return _do(lambda: D.insert(db, g.clinic, g.user, vid, f.get("kind"), f.get("site", ""), at=_at()), "The device is recorded.",
                   url_for("devices.visit", vid=vid))
    p = P.get(db, g.clinic["id"], v["patient_id"])
    rows = D.for_visit(db, g.clinic["id"], vid)
    found = DI.for_devices(db, g.clinic["id"], [r["id"] for r in rows])
    rows = [dict(r, reviews=D.reviews(db, g.clinic["id"], r["id"]), infections=found.get(r["id"], [])) for r in rows]
    return render_template("devices_visit.html", v=v, p=p, rows=rows, **_words())


@bp.get("/devices/patient/<int:pid>")
@clinical_required
def patient(pid):
    db = get_db()
    p = P.get(db, g.clinic["id"], pid)
    if not p:
        abort(404)
    rows = D.for_patient(db, g.clinic["id"], pid)
    found = DI.for_devices(db, g.clinic["id"], [r["id"] for r in rows])
    return render_template("devices_patient.html", p=p, rows=[dict(r, infections=found.get(r["id"], [])) for r in rows], **_words())


def _device(did):
    row = D.get(get_db(), g.clinic["id"], did)
    if not row:
        abort(404)
    return row


@bp.post("/devices/<int:did>/review")
@clinical_required
def review(did):
    row = _device(did)
    f = request.form
    return _do(lambda: D.review(get_db(), g.clinic, g.user, did, f.get("still_needed") == "1", f.get("site_ok") == "1", at=_at()),
               "The review is recorded.", url_for("devices.visit", vid=row["visit_id"]))


@bp.post("/devices/<int:did>/remove")
@clinical_required
def remove(did):
    row = _device(did)
    return _do(lambda: D.remove(get_db(), g.clinic, g.user, did, request.form.get("reason"), at=_at()), "The removal is recorded.",
               url_for("devices.visit", vid=row["visit_id"]))


@bp.post("/devices/<int:did>/strike")
@clinical_required
def strike(did):
    row = _device(did)
    return _do(lambda: D.strike(get_db(), g.clinic, g.user, did, request.form.get("reason")), "The record is struck out.",
               url_for("devices.visit", vid=row["visit_id"]))


# 0.198: infections linked to lines and catheters
@bp.post("/devices/<int:did>/infection")
@clinical_required
def infection(did):
    row = _device(did)
    return _do(lambda: DI.record(get_db(), g.clinic, g.user, did, request.form.get("on", "")), "The infection is recorded.",
                   url_for("devices.visit", vid=row["visit_id"]))


@bp.post("/devices/infection/<int:eid>/strike")
@clinical_required
def infection_strike(eid):
    row = DI.get(get_db(), g.clinic["id"], eid)
    if not row:
        abort(404)
    dev = D.get(get_db(), g.clinic["id"], row["device_id"])
    return _do(lambda: DI.strike(get_db(), g.clinic, g.user, eid, request.form.get("reason")), "The record is struck out.",
                   url_for("devices.visit", vid=dev["visit_id"]))
