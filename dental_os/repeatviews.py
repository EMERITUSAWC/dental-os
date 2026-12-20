"""Repeat prescription pages (version 0.178): the repeats due today, a person's repeats, one repeat with its issues, and authorising a written
prescription as a repeat. Clinical staff only; the service decides who may do each step."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import prescriptions as RX, repeats as R

bp = Blueprint("repeats", __name__)


def _patient(pid):
    p = get_db().execute("SELECT * FROM patients WHERE id = ? AND clinic_id = ?", (pid, g.clinic["id"])).fetchone()
    if not p:
        abort(404)
    return p


def _series(sid):
    s = R.get(get_db(), g.clinic["id"], sid)
    if not s:
        abort(404)
    return s


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except R.RepeatError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


@bp.get("/repeats")
@clinical_required
def due():
    return render_template("repeats_due.html", rows=R.due(get_db(), g.clinic), status=R.STATUS)


@bp.get("/patients/<int:pid>/repeats")
@clinical_required
def patient(pid):
    return render_template("repeats_patient.html", p=_patient(pid), rows=R.for_patient(get_db(), g.clinic, pid), status=R.STATUS)


@bp.route("/prescriptions/<int:rx_id>/repeat", methods=["GET", "POST"])
@clinical_required
def authorise(rx_id):
    db = get_db()
    rx = RX.get(db, g.clinic["id"], rx_id)
    if not rx:
        abort(404)
    have = R.for_prescription(db, g.clinic["id"], rx_id)
    if have:
        return redirect(url_for("repeats.series", sid=have["id"]))
    if request.method == "POST":
        try:
            sid = R.authorise(db, g.clinic, g.user, rx_id, request.form.get("issues"), request.form.get("interval_days"))
            db.commit()
            flash("The repeat is authorised. This prescription is issue 1.", "ok")
            return redirect(url_for("repeats.series", sid=sid))
        except R.RepeatError as exc:
            db.rollback()
            flash(str(exc), "error")
    return render_template("repeat_new.html", rx=rx, p=_patient(rx["patient_id"]), items=RX.items(db, rx_id), form=request.form)


@bp.get("/repeats/<int:sid>")
@clinical_required
def series(sid):
    db = get_db()
    s = _series(sid)
    v = R._view(db, s, R._today(g.clinic, None))
    return render_template("repeat_series.html", v=v, s=s, p=_patient(s["patient_id"]), items=RX.items(db, s["prescription_id"]),
                           issues=R.issues(db, sid), status=R.STATUS)


@bp.post("/repeats/<int:sid>/issue")
@clinical_required
def issue(sid):
    s = _series(sid)
    picked = [int(x) for x in request.form.getlist("item") if x.isdigit()]
    db, out = get_db(), {}

    def work():
        out["rx"] = R.issue(db, g.clinic, g.user, sid, request.form.get("still_taking") == "1", request.form.get("no_concerns") == "1",
                            picked, request.form.get("early_reason"))
    try:
        work()
        db.commit()
        flash("The issue is made. Dispense it from the pharmacy list.", "ok")
        return redirect(url_for("care.prescription_print", rx_id=out["rx"]))
    except R.RepeatError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(url_for("repeats.series", sid=s["id"]))


@bp.post("/repeats/<int:sid>/hold")
@clinical_required
def hold(sid):
    _series(sid)
    return _do(lambda: R.hold(get_db(), g.clinic, g.user, sid, request.form.get("reason")), "The repeat is on hold for the prescriber.",
               url_for("repeats.series", sid=sid))


@bp.post("/repeats/<int:sid>/resume")
@clinical_required
def resume(sid):
    _series(sid)
    return _do(lambda: R.resume(get_db(), g.clinic, g.user, sid), "The repeat is active again.", url_for("repeats.series", sid=sid))


@bp.post("/repeats/<int:sid>/cancel")
@clinical_required
def cancel(sid):
    _series(sid)
    return _do(lambda: R.cancel(get_db(), g.clinic, g.user, sid, request.form.get("reason")), "The rest of the repeat is cancelled.",
               url_for("repeats.series", sid=sid))
