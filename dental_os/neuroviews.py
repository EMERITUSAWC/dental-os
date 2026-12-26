"""Neurological observations pages (version 0.244): the board and one visit's chart. Clinical staff only."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import neuroobs as NO

bp = Blueprint("neuro", __name__)


def _visit(vid):
    row = get_db().execute("""SELECT v.*, p.first_name, p.last_name FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                              WHERE v.id = ? AND v.clinic_id = ?""", (vid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row


def _words():
    return {"eyes": NO.EYE, "verbals": NO.VERBAL, "motors": NO.MOTOR, "pupils": NO.PUPIL, "sources": NO.SOURCES, "visit_types": NO.VISIT_TYPES}


@bp.get("/neuro")
@clinical_required
def board():
    return render_template("neuro.html", rows=NO.board(get_db(), g.clinic), **_words())


@bp.get("/neuro/visit/<int:vid>")
@clinical_required
def visit(vid):
    v = _visit(vid)
    return render_template("neuro_visit.html", v=v, sets=NO.for_visit(get_db(), g.clinic["id"], vid), **_words())


@bp.post("/neuro/visit/<int:vid>")
@clinical_required
def record(vid):
    _visit(vid)
    f, db = request.form, get_db()
    try:
        NO.record(db, g.clinic, g.user, vid, f.get("eye") or "", f.get("verbal") or "", f.get("motor") or "", f.get("left") or "", f.get("right") or "",
                  f.get("left_mm") or None, f.get("right_mm") or None, f.get("reason") or "", f.get("at"))
        db.commit()
        flash("The neurological observations are recorded.", "ok")
    except NO.NeuroError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(url_for("neuro.visit", vid=vid))
