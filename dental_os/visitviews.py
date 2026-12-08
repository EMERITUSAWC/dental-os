"""Visit type screens (version 0.80): the patient's Visits tab and the clinic board of who is here and who is coming."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .safeurl import local_path
from .services import patients as P, visits as VS

bp = Blueprint("visits", __name__)


def _patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return p


def _visit(vid):
    row = VS.get(get_db(), g.clinic["id"], vid)
    if not row:
        abort(404)
    return row


def _providers():
    return get_db().execute("SELECT id, name FROM providers WHERE clinic_id = ? AND active = 1 ORDER BY name", (g.clinic["id"],)).fetchall()


def _back(pid):
    return local_path(request.form.get("back")) or url_for("visits.patient", pid=pid)


def _do(pid, work, done):
    """Run one change. A refused change shows its reason and stores nothing."""
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except VS.VisitError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(_back(pid))


@bp.get("/visits")
@clinical_required
def board():
    db = get_db()
    data = VS.board(db, g.clinic)
    return render_template("visit_board.html", b=data, triage=VS.TRIAGE, types=VS.TYPES, allowed=VS.ALLOWED, dispositions=VS.DISPOSITIONS)


@bp.get("/patients/<int:pid>/visits")
@clinical_required
def patient(pid):
    p = _patient(pid)
    rows = VS.for_patient(get_db(), g.clinic["id"], pid)
    return render_template("visits.html", p=p, rows=rows, providers=_providers(), types=VS.TYPES, triage=VS.TRIAGE, allowed=VS.ALLOWED,
                           dispositions=VS.DISPOSITIONS, words=VS.STATUS_WORDS)


@bp.post("/patients/<int:pid>/visits/arrive")
@clinical_required
def arrive(pid):
    _patient(pid)
    f = request.form
    return _do(pid, lambda: VS.arrive(get_db(), g.clinic, g.user["id"], pid, f.get("visit_type") or "", f.get("reason"), f.get("location"),
                                      f.get("provider_id", type=int), f.get("triage_level"), None, f.get("appointment_id", type=int)),
               "Arrival registered.")


@bp.post("/patients/<int:pid>/visits/plan")
@clinical_required
def plan(pid):
    _patient(pid)
    f = request.form
    return _do(pid, lambda: VS.plan(get_db(), g.clinic, g.user["id"], pid, f.get("visit_type") or "", f.get("planned_for"), f.get("reason"), f.get("location"),
                                    f.get("provider_id", type=int), f.get("appointment_id", type=int)),
               "Visit planned.")


@bp.post("/visits/<int:vid>/begin")
@clinical_required
def begin(vid):
    v = _visit(vid)
    f = request.form
    return _do(v["patient_id"], lambda: VS.arrive(get_db(), g.clinic, g.user["id"], v["patient_id"], v["visit_type"], f.get("reason"), f.get("location"),
                                                  f.get("provider_id", type=int), None, vid), "Arrival registered.")


@bp.post("/visits/<int:vid>/finish")
@clinical_required
def finish(vid):
    v = _visit(vid)
    f = request.form
    return _do(v["patient_id"], lambda: VS.finish(get_db(), g.clinic, g.user["id"], vid, f.get("disposition") or "", f.get("left_at") or None, f.get("note")),
               "Visit finished.")


@bp.post("/visits/<int:vid>/admit")
@clinical_required
def admit(vid):
    v = _visit(vid)
    f = request.form
    return _do(v["patient_id"], lambda: VS.admit_from_emergency(get_db(), g.clinic, g.user["id"], vid, f.get("location"), f.get("provider_id", type=int),
                                                                f.get("reason") or None), "Admitted. The stay has started.")


@bp.post("/visits/<int:vid>/cancel")
@clinical_required
def cancel(vid):
    v = _visit(vid)
    return _do(v["patient_id"], lambda: VS.cancel(get_db(), g.clinic, g.user["id"], vid, request.form.get("reason")), "Visit cancelled.")


@bp.post("/visits/<int:vid>/no-show")
@clinical_required
def no_show(vid):
    v = _visit(vid)
    return _do(v["patient_id"], lambda: VS.no_show(get_db(), g.clinic, g.user["id"], vid), "Marked as did not come.")
