"""Problem list and register screens (version 0.99): one person's coded problems and register reviews, and the clinic's disease registers
with who is due a review. Clinical staff only (not front desk); the review intervals are set by managers (checked in the service)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .safeurl import local_path
from .services import patients as P, problems as PR
from .services.ghclaims import diagnoses

bp = Blueprint("problems", __name__)


def _do(work, done, back):
    """Run one change. A refused change shows its reason and stores nothing."""
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except PR.ProblemError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return p


def _words():
    return {"registers": PR.REGISTERS, "status_words": PR.STATUS_WORDS}


@bp.get("/patients/<int:pid>/problems")
@clinical_required
def patient(pid):
    p = _patient(pid)
    db = get_db()
    rows = PR.for_patient(db, g.clinic["id"], pid)
    on = sorted({r["register"] for r in rows if r["register"] and r["status"] == "active"})
    return render_template("problems_patient.html", p=p, rows=rows, on=on, reviews=PR.reviews_for_patient(db, g.clinic["id"], pid),
                           suggested=PR.suggestions(db, g.clinic["id"], pid), readings=PR.latest_readings(db, g.clinic["id"], pid),
                           dx=diagnoses(db, g.clinic["id"]), **_words())


@bp.post("/patients/<int:pid>/problems")
@clinical_required
def add(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: PR.add(get_db(), g.clinic, g.user, pid, f.get("code"), f.get("title"), f.get("onset")),
               "The problem is added.", url_for("problems.patient", pid=pid))


@bp.post("/problems/<int:prid>/resolve")
@clinical_required
def resolve(prid):
    row = get_db().execute("SELECT patient_id FROM patient_problems WHERE id = ? AND clinic_id = ?", (prid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: PR.resolve(get_db(), g.clinic, g.user, prid, request.form.get("on")), "The problem is marked resolved.",
               url_for("problems.patient", pid=row["patient_id"]))


@bp.post("/patients/<int:pid>/registers/<register>/review")
@clinical_required
def review(pid, register):
    _patient(pid)
    back = local_path(request.form.get("back")) or url_for("problems.patient", pid=pid)
    f = request.form
    readings = {k: f.get(k) for k in PR.READINGS}
    return _do(lambda: PR.review(get_db(), g.clinic, g.user, pid, register, f.get("on"), readings=readings), "The review is recorded.", back)


@bp.get("/registers")
@clinical_required
def registers():
    db = get_db()
    register = request.args.get("register") or None
    if register is not None and register not in PR.REGISTERS:
        abort(404)
    rows = PR.members(db, g.clinic, register) if register else None
    possible = PR.possible_members(db, g.clinic, register) if register else None
    return render_template("registers.html", summary=PR.summary(db, g.clinic), register=register, rows=rows, possible=possible,
                           settings=PR.settings(db, g.clinic["id"]), intervals=PR.intervals(db, g.clinic["id"]), **_words())


@bp.post("/registers/intervals")
@clinical_required
def set_interval():
    f = request.form
    return _do(lambda: PR.set_interval(get_db(), g.clinic, g.user, f.get("register"), f.get("months")), "The review interval is saved.",
               url_for("problems.registers"))


@bp.post("/registers/targets")
@clinical_required
def set_targets():
    f = request.form
    return _do(lambda: PR.set_targets(get_db(), g.clinic, g.user, f.get("register"), f.get("bp_sys"), f.get("bp_dia"), f.get("hba1c")),
               "The targets are saved.", url_for("problems.registers", register=f.get("register")) if f.get("register") in PR.REGISTERS
               else url_for("problems.registers"))


@bp.post("/registers/<register>/remind")
@clinical_required
def remind(register):
    if register not in PR.REGISTERS:
        abort(404)
    db = get_db()
    try:
        n = PR.queue_reminders(db, g.clinic, g.user, register)
        db.commit()
        flash("Messages added to the send list." if n["queued"] else
              "Nobody new to message: the rest have not agreed to messages, or already have one waiting.", "ok")
    except PR.ProblemError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(url_for("problems.registers", register=register))
