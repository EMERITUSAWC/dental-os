"""Emergency department flow pages (version 0.171): people waiting for admission with the report, and one visit's senior review and bed
request. Clinical staff only."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import edflow as EF, emergency as E
from .services.timeutil import now_local

bp = Blueprint("edflow", __name__)


def _visit(vid):
    row = get_db().execute("""SELECT v.*, p.first_name, p.last_name FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                              WHERE v.id = ? AND v.clinic_id = ? AND v.visit_type = 'emergency'""", (vid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except EF.FlowError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


@bp.get("/ed/admissions")
@clinical_required
def admissions():
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = EF.report(db, g.clinic, start, end)
    except EF.FlowError as exc:
        flash(str(exc), "error")
    return render_template("ed_admissions.html", rows=EF.waiting(db, g.clinic), r=data, start=start, end=end)


@bp.get("/ed/<int:vid>/flow")
@clinical_required
def visit(vid):
    v = _visit(vid)
    return render_template("ed_flow.html", v=v, episode=E.get(get_db(), g.clinic["id"], vid), marks=EF.for_visit(get_db(), g.clinic["id"], vid),
                           kinds=EF.KINDS, decisions=E.DECISIONS)


@bp.post("/ed/<int:vid>/senior-review")
@clinical_required
def senior_review(vid):
    _visit(vid)
    return _do(lambda: EF.senior_review(get_db(), g.clinic, g.user, vid, request.form.get("at")), "The senior review is recorded.",
               url_for("edflow.visit", vid=vid))


@bp.post("/ed/<int:vid>/bed-request")
@clinical_required
def bed_request(vid):
    _visit(vid)
    return _do(lambda: EF.bed_request(get_db(), g.clinic, g.user, vid, request.form.get("at")), "The bed request is recorded.",
               url_for("edflow.visit", vid=vid))
