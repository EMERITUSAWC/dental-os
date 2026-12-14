"""Discharge summaries (version 0.109): the stays waiting for a summary, one person's stays, and writing one summary from a draft filled from the
record. Clinical staff only (not front desk); a dentist or a manager signs it off."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import discharge as D, patients as P, visits as V

bp = Blueprint("discharge", __name__)


def _words():
    return {"visit_types": V.TYPES, "dispositions": V.DISPOSITIONS}


def _owned_visit(vid):
    row = get_db().execute("SELECT * FROM visits WHERE id = ? AND clinic_id = ?", (vid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row


@bp.get("/discharge")
@clinical_required
def waiting():
    return render_template("discharge_waiting.html", rows=D.waiting(get_db(), g.clinic), **_words())


@bp.get("/discharge/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return render_template("discharge_patient.html", p=p, rows=D.for_patient(get_db(), g.clinic["id"], pid), **_words())


@bp.route("/discharge/visit/<int:vid>", methods=["GET", "POST"])
@clinical_required
def write(vid):
    db = get_db()
    visit = _owned_visit(vid)
    if request.method == "POST":
        try:
            lid = D.save(db, g.clinic, g.user, vid, request.form.get("body"), request.form.get("addressee"))
            db.commit()
            flash("The discharge summary is saved.", "ok")
            return redirect(url_for("care.letter_print", lid=lid))
        except D.DischargeError as exc:
            db.rollback()
            flash(str(exc), "error")
    try:
        d = D.draft(db, g.clinic, vid)
    except D.DischargeError as exc:
        flash(str(exc), "error")
        return redirect(url_for("discharge.patient", pid=visit["patient_id"]))
    body = request.form.get("body") if request.method == "POST" else d["body"]
    return render_template("discharge_write.html", d=d, body=body, addressee=request.form.get("addressee", ""), **_words())
