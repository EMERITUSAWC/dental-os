"""Blood glucose chart pages (version 0.248): the board, one visit's chart and the clinic's range. Clinical staff only; the range is a manager's."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required, manager_required
from .db import get_db
from .services import glucosechart as GC

bp = Blueprint("glucose", __name__)


def _visit(vid):
    row = get_db().execute("""SELECT v.*, p.first_name, p.last_name FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                              WHERE v.id = ? AND v.clinic_id = ?""", (vid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row


def _range():
    r = GC.settings(get_db(), g.clinic["id"])
    return {"rng": r, "low": GC.show(r["low_tenths"]) if r else None, "high": GC.show(r["high_tenths"]) if r else None, "flags": GC.FLAGS,
            "visit_types": GC.VISIT_TYPES}


def _do(fn, ok, back):
    db = get_db()
    try:
        fn()
        db.commit()
        flash(ok, "ok")
    except GC.GlucoseError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


@bp.get("/glucose")
@clinical_required
def board():
    return render_template("glucose.html", rows=GC.board(get_db(), g.clinic), **_range())


@bp.get("/glucose/visit/<int:vid>")
@clinical_required
def visit(vid):
    v = _visit(vid)
    return render_template("glucose_visit.html", v=v, rows=GC.for_visit(get_db(), g.clinic["id"], vid), **_range())


@bp.post("/glucose/visit/<int:vid>")
@clinical_required
def record(vid):
    _visit(vid)
    f = request.form
    return _do(lambda: GC.record(get_db(), g.clinic, g.user, vid, f.get("glucose") or "", f.get("ketones") or None, f.get("action") or "",
                                 f.get("recheck_at") or None, f.get("at")),
               "The blood glucose is recorded.", url_for("glucose.visit", vid=vid))


@bp.post("/glucose/range")
@manager_required
def save_range():
    f = request.form
    return _do(lambda: GC.save_range(get_db(), g.clinic, g.user, f.get("low") or "", f.get("high") or ""), "The clinic's range is saved.",
               url_for("glucose.board"))
