"""Bowel chart pages (version 0.247): the board and one visit's chart. Clinical staff only."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import bowel as B

bp = Blueprint("bowel", __name__)


def _visit(vid):
    row = get_db().execute("""SELECT v.*, p.first_name, p.last_name FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                              WHERE v.id = ? AND v.clinic_id = ?""", (vid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row


def _words():
    return {"types": B.TYPES, "bands": B.BANDS, "amounts": B.AMOUNTS, "sources": B.SOURCES, "visit_types": B.VISIT_TYPES}


@bp.get("/bowel")
@clinical_required
def board():
    return render_template("bowel.html", rows=B.board(get_db(), g.clinic), **_words())


@bp.get("/bowel/visit/<int:vid>")
@clinical_required
def visit(vid):
    v = _visit(vid)
    return render_template("bowel_visit.html", v=v, rows=B.for_visit(get_db(), g.clinic["id"], vid), **_words())


@bp.post("/bowel/visit/<int:vid>")
@clinical_required
def record(vid):
    _visit(vid)
    f, db = request.form, get_db()
    try:
        B.record(db, g.clinic, g.user, vid, f.get("stool_type") or "", f.get("amount") or "", f.get("colour") or "", f.get("sample_sent") == "1",
                 f.get("note") or "", f.get("at"))
        db.commit()
        flash("The bowel movement is recorded.", "ok")
    except B.BowelError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(url_for("bowel.visit", vid=vid))
