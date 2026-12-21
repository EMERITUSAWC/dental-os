"""Sepsis screen pages (version 0.166): the board of open screens with what is overdue and the report, and one person's page where a screen is
made on the visit going on and its steps are recorded. Clinical staff only."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required, manager_required
from .db import get_db
from .services import sepsis as S, sepsisprompt as SP
from .services.timeutil import now_local

bp = Blueprint("sepsis", __name__)



def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except (S.SepsisError, SP.PromptError) as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _whole(text):
    text = (text or "").strip()
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else None


def _patient(pid):
    p = get_db().execute("SELECT * FROM patients WHERE id = ? AND clinic_id = ?", (pid, g.clinic["id"])).fetchone()
    if not p:
        abort(404)
    return p


def _screen(sid):
    row = get_db().execute("SELECT * FROM sepsis_screens WHERE id = ? AND clinic_id = ?", (sid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row


def _words():
    return {"bands": S.BANDS, "outcomes": S.OUTCOMES, "steps": S.STEPS}


@bp.get("/sepsis")
@clinical_required
def board():
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = S.report(db, g.clinic, start, end)
    except S.SepsisError as exc:
        flash(str(exc), "error")
    return render_template("sepsis.html", rows=S.board(db, g.clinic), r=data, start=start, end=end, prompts=SP.prompts(db, g.clinic),
                           prompt_from=SP.threshold(db, g.clinic["id"]), dismiss_reasons=SP.DISMISS_REASONS, **_words())


@bp.get("/sepsis/patient/<int:pid>")
@clinical_required
def patient(pid):
    p = _patient(pid)
    db = get_db()
    visit = db.execute("SELECT id, visit_type, arrived_at FROM visits WHERE clinic_id = ? AND patient_id = ? AND status = 'in' ORDER BY id DESC LIMIT 1",
                       (g.clinic["id"], pid)).fetchone()
    now = now_local(g.clinic["timezone"])
    screens = [dict(r, overdue=S.overdue(r, now), reading=S.reading(db, g.clinic["id"], r["id"])) for r in S.for_patient(db, g.clinic["id"], pid)]
    readings = S.readings_for_visit(db, g.clinic["id"], visit["id"]) if visit else []                     # 0.189
    return render_template("sepsis_patient.html", p=p, visit=visit, screens=screens, readings=readings, parts=S.PARTS, **_words())


@bp.post("/sepsis/patient/<int:pid>/screen")
@clinical_required
def screen(pid):
    _patient(pid)
    f = request.form
    return _do(lambda: S.screen(get_db(), g.clinic, g.user, _whole(f.get("visit_id")), _whole(f.get("news2")), f.get("other_high") == "1",
                                f.get("other_moderate") == "1", f.get("concern") == "1", f.get("at"),
                                observation_id=(_whole(f.get("observation_id")) or -1) if (f.get("observation_id") or "").strip() else None),
               "The sepsis screen is recorded.", url_for("sepsis.patient", pid=pid))


@bp.post("/sepsis/<int:sid>/step")
@clinical_required
def step(sid):
    row = _screen(sid)
    return _do(lambda: S.step(get_db(), g.clinic, g.user, sid, request.form.get("step") or "", request.form.get("at")), "The step is recorded.",
               url_for("sepsis.patient", pid=row["patient_id"]))


@bp.post("/sepsis/<int:sid>/close")
@clinical_required
def close(sid):
    row = _screen(sid)
    return _do(lambda: S.close(get_db(), g.clinic, g.user, sid, request.form.get("outcome") or "", request.form.get("at")), "The sepsis screen is closed.",
               url_for("sepsis.patient", pid=row["patient_id"]))


# 0.226: a prompt to consider a screen from a high NEWS2
@bp.post("/sepsis/prompt/setting")
@manager_required
def prompt_setting():
    return _do(lambda: SP.set_threshold(get_db(), g.clinic, g.user, request.form.get("news2_from") or ""), "The prompt setting is saved.",
               url_for("sepsis.board"))


@bp.post("/sepsis/prompt/<int:oid>/dismiss")
@clinical_required
def prompt_dismiss(oid):
    return _do(lambda: SP.dismiss(get_db(), g.clinic, g.user, oid, request.form.get("reason")), "The set is marked as not needing a screen.",
               url_for("sepsis.board"))
