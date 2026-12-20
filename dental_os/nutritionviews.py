"""Nutrition screening pages (version 0.159): the board of adults to screen or refer, the report, and one stay's page. Clinical staff only."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import nutrition as NU
from .services.timeutil import now_local

bp = Blueprint("nutrition", __name__)


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except NU.NutritionError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _visit(vid):
    row = get_db().execute("""SELECT v.*, p.first_name, p.last_name FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                              WHERE v.id = ? AND v.clinic_id = ?""", (vid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row


def _height(text):
    text = (text or "").strip()
    if not text:
        return None
    return int(text) if text.isascii() and text.isdigit() and len(text) < 5 else -1


def _words():
    return {"risks": NU.RISKS, "next_step": NU.NEXT_STEP}


@bp.get("/nutrition")
@clinical_required
def board():
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = NU.report(db, g.clinic, start, end)
    except NU.NutritionError as exc:
        flash(str(exc), "error")
    return render_template("nutrition.html", b=NU.board(db, g.clinic), r=data, start=start, end=end, **_words())


@bp.get("/nutrition/visit/<int:vid>")
@clinical_required
def visit(vid):
    v = _visit(vid)
    return render_template("nutrition_visit.html", v=v, screens=NU.for_visit(get_db(), g.clinic["id"], vid), stay_types=NU.STAY_TYPES, **_words())


@bp.post("/nutrition/visit/<int:vid>/screen")
@clinical_required
def screen(vid):
    _visit(vid)
    f = request.form
    judged = (f.get("judged") or "").strip() or None
    return _do(lambda: NU.screen(get_db(), g.clinic, g.user, vid, f.get("weight") or None, _height(f.get("height")), f.get("usual_weight") or None,
                                 f.get("acute") == "1", judged, f.get("at")),
               "The nutrition screen is recorded.", url_for("nutrition.visit", vid=vid))


@bp.post("/nutrition/screen/<int:sid>/refer")
@clinical_required
def refer(sid):
    row = get_db().execute("SELECT visit_id FROM nutrition_screens WHERE id = ? AND clinic_id = ?", (sid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: NU.refer(get_db(), g.clinic, g.user, sid, request.form.get("at")), "The referral to a dietitian is recorded.",
               url_for("nutrition.visit", vid=row["visit_id"]))
