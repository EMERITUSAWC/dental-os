"""Food and drink chart pages (version 0.174): the board, and one stay's chart with its review. Clinical staff only."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import foodchart as FC

bp = Blueprint("food", __name__)


def _do(work, done, back):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except FC.FoodError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(back)


def _visit(vid):
    row = get_db().execute("""SELECT v.*, p.first_name, p.last_name FROM visits v JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
                              WHERE v.id = ? AND v.clinic_id = ?""", (vid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return row


def _ml(text):
    text = (text or "").strip()
    if not text:
        return None
    return int(text) if text.isascii() and text.isdigit() and len(text) < 6 else -1


def _words():
    return {"meals": FC.MEALS, "portions": FC.PORTION_WORDS, "reasons": FC.STRIKE_REASONS, "outcomes": FC.OUTCOMES}


@bp.get("/food")
@clinical_required
def board():
    return render_template("food.html", b=FC.board(get_db(), g.clinic), days=FC.CHART_DAYS, **_words())


@bp.get("/food/visit/<int:vid>")
@clinical_required
def visit(vid):
    v = _visit(vid)
    return render_template("food_visit.html", v=v, data=FC.for_visit(get_db(), g.clinic["id"], vid), stay_types=FC.STAY_TYPES, **_words())


@bp.post("/food/visit/<int:vid>/record")
@clinical_required
def record(vid):
    _visit(vid)
    f = request.form
    meal = f.get("meal") or None
    portion = f.get("portion") or None
    return _do(lambda: FC.record(get_db(), g.clinic, g.user, vid, meal, portion, f.get("supplement") == "1", _ml(f.get("drink_ml")), f.get("at")),
               "The entry is recorded.", url_for("food.visit", vid=vid))


@bp.post("/food/entry/<int:eid>/strike")
@clinical_required
def strike(eid):
    row = get_db().execute("SELECT visit_id FROM food_intake WHERE id = ? AND clinic_id = ?", (eid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: FC.strike(get_db(), g.clinic, g.user, eid, request.form.get("reason") or ""), "The entry is struck out.",
               url_for("food.visit", vid=row["visit_id"]))


@bp.post("/food/screen/<int:sid>/review")
@clinical_required
def review(sid):
    row = get_db().execute("SELECT visit_id FROM nutrition_screens WHERE id = ? AND clinic_id = ?", (sid, g.clinic["id"])).fetchone()
    if not row:
        abort(404)
    return _do(lambda: FC.review(get_db(), g.clinic, g.user, sid, request.form.get("outcome") or "", request.form.get("at")),
               "The food chart review is recorded.", url_for("food.visit", vid=row["visit_id"]))
