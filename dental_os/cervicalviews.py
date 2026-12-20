"""Cervical screening screens (version 0.149): the board (women with a screen, treatment, referral or retest due now, and how many women of
30 to 49 were screened in the last five years, with a report for a period) and one woman's page. Clinical staff only (not front desk)."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import cervical as CV, maternity as M, patients as P

bp = Blueprint("cervical", __name__)


def _words():
    return {"cv_methods": CV.METHODS, "cv_results": CV.RESULTS, "cv_triage": CV.TRIAGE, "cv_treatments": CV.TREATMENTS, "cv_dues": CV.DUES,
            "strike_reasons": M.STRIKE_REASONS}


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except CV.CervicalError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _patient(pid):
    p = P.get(get_db(), g.clinic["id"], pid)
    if not p:
        abort(404)
    return p


def _today():
    from .services.timeutil import now_local
    return now_local(g.clinic["timezone"]).date()


@bp.get("/cervical")
@clinical_required
def board():
    today = _today()
    start, end = request.args.get("start") or today.replace(month=1, day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = CV.report(get_db(), g.clinic, start, end)
    except CV.CervicalError as exc:
        flash(str(exc), "error")
    return render_template("cervical_board.html", b=CV.board(get_db(), g.clinic), r=data, start=start, end=end, **_words())


@bp.get("/cervical/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    return render_template("cervical_patient.html", p=p, c=CV.for_patient(get_db(), g.clinic, pid), today=_today().isoformat(), **_words())


@bp.post("/cervical/patient/<int:pid>")
@clinical_required
def screen(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: CV.add_screen(get_db(), g.clinic, g.user, pid, f.get("method") or "", f.get("result") or "", (f.get("screened_on") or "").strip() or None,
                                     f.get("triage") or ""), "The screen is recorded.", url_for("cervical.patient", pid=pid))


def _back(sid):
    row = get_db().execute("SELECT patient_id FROM cervical_screens WHERE id = ? AND clinic_id = ?", (sid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return url_for("cervical.patient", pid=row["patient_id"])


@bp.post("/cervical/screen/<int:sid>/treat")
@clinical_required
def treat(sid):
    back = _back(sid)
    f = request.form
    return _do(lambda: CV.treat(get_db(), g.clinic, g.user, sid, f.get("treatment") or "", (f.get("treated_on") or "").strip() or None),
               "The treatment is recorded.", back)


@bp.post("/cervical/screen/<int:sid>/strike")
@clinical_required
def strike(sid):
    back = _back(sid)
    return _do(lambda: CV.strike(get_db(), g.clinic, g.user, sid, request.form.get("reason")), "The screen is struck out.", back)
