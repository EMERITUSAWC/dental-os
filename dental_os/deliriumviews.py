"""Delirium screening pages (version 0.160): the board, the report, and one stay's page with the 4AT. Clinical staff only."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import delirium as DE
from .services.timeutil import now_local

bp = Blueprint("delirium", __name__)


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except DE.DeliriumError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _visit(vid):
    row = get_db().execute("""SELECT v.*, p.first_name, p.last_name FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                              WHERE v.id = ? AND v.clinic_id = ?""", (vid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row


def _words():
    return {"alertness": DE.ALERTNESS, "amt4": DE.AMT4, "months": DE.MONTHS, "change": DE.CHANGE, "bands": DE.BANDS, "outcomes": DE.OUTCOMES}


@bp.get("/delirium")
@clinical_required
def board():
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = DE.report(db, g.clinic, start, end)
    except DE.DeliriumError as exc:
        flash(str(exc), "error")
    return render_template("delirium.html", b=DE.board(db, g.clinic), r=data, start=start, end=end, **_words())


@bp.get("/delirium/visit/<int:vid>")
@clinical_required
def visit(vid):
    v = _visit(vid)
    return render_template("delirium_visit.html", v=v, screens=DE.for_visit(get_db(), g.clinic["id"], vid), stay_types=DE.STAY_TYPES, **_words())


@bp.post("/delirium/visit/<int:vid>/screen")
@clinical_required
def screen(vid):
    _visit(vid)
    f = request.form
    return _do(lambda: DE.screen(get_db(), g.clinic, g.user, vid, f.get("alertness") or "", f.get("amt4") or "", f.get("months") or "",
                                 f.get("change") or "", f.get("reason") or "", f.get("at")),
               "The delirium screen is recorded.", url_for("delirium.visit", vid=vid))


@bp.post("/delirium/screen/<int:sid>/assess")
@clinical_required
def assess(sid):
    row = get_db().execute("SELECT visit_id FROM delirium_screens WHERE id = ? AND clinic_id = ?", (sid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: DE.assess(get_db(), g.clinic, g.user, sid, request.form.get("outcome") or "", request.form.get("at")),
               "The clinical assessment is recorded.", url_for("delirium.visit", vid=row["visit_id"]))
