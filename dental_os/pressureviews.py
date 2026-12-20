"""Pressure ulcer care pages (version 0.156): the ward board of stays waiting for an assessment, a skin assessment or a change of position, the
report, and one stay's page. Clinical staff only."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import pressure as PR
from .services.timeutil import now_local

bp = Blueprint("pressure", __name__)


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except PR.PressureError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _whole(text):
    text = (text or "").strip()
    return int(text) if text.isascii() and text.isdigit() and len(text) < 10 else None


def _visit(vid):
    row = get_db().execute("""SELECT v.*, p.first_name, p.last_name FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                              WHERE v.id = ? AND v.clinic_id = ?""", (vid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row


def _words():
    return {"risks": PR.RISKS, "scales": PR.SCALES, "categories": PR.CATEGORIES, "limits": PR.TURN_HOURS}


@bp.get("/pressure")
@clinical_required
def board():
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = PR.report(db, g.clinic, start, end)
    except PR.PressureError as exc:
        flash(str(exc), "error")
    return render_template("pressure.html", b=PR.board(db, g.clinic), r=data, start=start, end=end, **_words())


@bp.get("/pressure/visit/<int:vid>")
@clinical_required
def visit(vid):
    v = _visit(vid)
    return render_template("pressure_visit.html", v=v, data=PR.for_visit(get_db(), g.clinic["id"], vid, now_local(g.clinic["timezone"])),
                           stay_types=PR.STAY_TYPES, **_words())


@bp.post("/pressure/visit/<int:vid>/assess")
@clinical_required
def assess(vid):
    _visit(vid)
    f = request.form
    scale = f.get("scale") or ""
    score = _whole(f.get("score")) if (f.get("score") or "").strip() else None
    return _do(lambda: PR.assess(get_db(), g.clinic, g.user, vid, f.get("risk") or "", scale, score, f.get("skin_checked") == "1", f.get("at")),
               "The pressure ulcer risk is recorded.", url_for("pressure.visit", vid=vid))


@bp.post("/pressure/visit/<int:vid>/turn")
@clinical_required
def turn(vid):
    _visit(vid)
    return _do(lambda: PR.turn(get_db(), g.clinic, g.user, vid, request.form.get("at")), "The change of position is recorded.",
               url_for("pressure.visit", vid=vid))


@bp.post("/pressure/visit/<int:vid>/ulcer")
@clinical_required
def ulcer(vid):
    _visit(vid)
    f = request.form
    seen = {"yes": True, "no": False}.get(f.get("on_admission") or "")
    return _do(lambda: PR.add_ulcer(get_db(), g.clinic, g.user, vid, f.get("site"), f.get("category") or "", seen, f.get("device") == "1", f.get("at")),
               "The ulcer is recorded.", url_for("pressure.visit", vid=vid))


@bp.post("/pressure/ulcer/<int:uid>/heal")
@clinical_required
def heal(uid):
    row = get_db().execute("SELECT visit_id FROM pressure_ulcers WHERE id = ? AND clinic_id = ?", (uid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: PR.heal(get_db(), g.clinic, g.user, uid, request.form.get("at")), "The ulcer is marked healed.",
               url_for("pressure.visit", vid=row["visit_id"]))
