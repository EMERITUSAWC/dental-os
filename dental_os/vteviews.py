"""VTE risk assessment pages (version 0.155): the list of stays waiting for an assessment or a first dose, the report, and one stay's page where
assessments and the first dose are recorded. Clinical staff only."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import vte as VT
from .services.timeutil import now_local

bp = Blueprint("vte", __name__)


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except VT.VteError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _visit(vid):
    row = get_db().execute("""SELECT v.*, p.first_name, p.last_name FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                              WHERE v.id = ? AND v.clinic_id = ?""", (vid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row


@bp.get("/vte")
@clinical_required
def worklist():
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = VT.report(db, g.clinic, start, end)
    except VT.VteError as exc:
        flash(str(exc), "error")
    return render_template("vte.html", w=VT.worklist(db, g.clinic), r=data, start=start, end=end, limit=VT.START_HOURS)


@bp.get("/vte/visit/<int:vid>")
@clinical_required
def visit(vid):
    v = _visit(vid)
    return render_template("vte_visit.html", v=v, data=VT.for_visit(get_db(), g.clinic["id"], vid), risk=VT.RISK, plans=VT.PLANS,
                           admitted=VT.admitted_at(get_db(), g.clinic["id"], v), stay_types=VT.STAY_TYPES)


@bp.post("/vte/visit/<int:vid>/assess")
@clinical_required
def assess(vid):
    _visit(vid)
    f = request.form
    return _do(lambda: VT.assess(get_db(), g.clinic, g.user, vid, f.get("vte_risk") or "", f.get("bleeding_risk") or "", f.get("plan") or "",
                                 f.get("info_given") == "1", f.get("at")), "The VTE assessment is recorded.", url_for("vte.visit", vid=vid))


@bp.post("/vte/visit/<int:vid>/dose")
@clinical_required
def dose(vid):
    _visit(vid)
    return _do(lambda: VT.first_dose(get_db(), g.clinic, g.user, vid, request.form.get("at")), "The first dose is recorded.",
               url_for("vte.visit", vid=vid))
