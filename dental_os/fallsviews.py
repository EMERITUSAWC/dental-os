"""Falls in hospital pages (version 0.164): the board of assessments due and falls waiting for the medical examination, the report, and one
stay's page. Clinical staff only."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import falls as FA
from .services.timeutil import now_local

bp = Blueprint("falls", __name__)


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except FA.FallsError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _visit(vid):
    row = get_db().execute("""SELECT v.*, p.first_name, p.last_name FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                              WHERE v.id = ? AND v.clinic_id = ?""", (vid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row


def _yes_no(value):
    return {"yes": True, "no": False}.get(value or "")


def _words():
    return {"parts": FA.PARTS, "harms": FA.HARMS, "good": FA.GOOD}


@bp.get("/falls")
@clinical_required
def board():
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = FA.report(db, g.clinic, start, end)
    except FA.FallsError as exc:
        flash(str(exc), "error")
    return render_template("falls.html", b=FA.board(db, g.clinic), r=data, start=start, end=end, **_words())


@bp.get("/falls/visit/<int:vid>")
@clinical_required
def visit(vid):
    v = _visit(vid)
    return render_template("falls_visit.html", v=v, data=FA.for_visit(get_db(), g.clinic["id"], vid), stay_types=FA.STAY_TYPES, **_words())


@bp.post("/falls/visit/<int:vid>/assess")
@clinical_required
def assess(vid):
    _visit(vid)
    f = request.form
    done = [p for p in FA.PARTS if f.get(p) == "1"]
    return _do(lambda: FA.assess(get_db(), g.clinic, g.user, vid, done, f.get("reason") or "", f.get("at")),
               "The falls assessment is recorded.", url_for("falls.visit", vid=vid))


@bp.post("/falls/visit/<int:vid>/fall")
@clinical_required
def fall(vid):
    _visit(vid)
    f = request.form
    signs = _yes_no(f.get("injury_signs"))
    moved = _yes_no(f.get("moved_safely")) if signs else None
    return _do(lambda: FA.record_fall(get_db(), g.clinic, g.user, vid, _yes_no(f.get("checked_first")), signs, moved, _yes_no(f.get("head_injury")),
                                      f.get("vulnerable") == "1", f.get("at")),
               "The fall is recorded.", url_for("falls.visit", vid=vid))


@bp.post("/falls/fall/<int:fid>/examine")
@clinical_required
def examine(fid):
    row = get_db().execute("SELECT visit_id FROM inpatient_falls WHERE id = ? AND clinic_id = ?", (fid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: FA.examine(get_db(), g.clinic, g.user, fid, request.form.get("harm") or "", request.form.get("at")),
               "The medical examination is recorded.", url_for("falls.visit", vid=row["visit_id"]))
