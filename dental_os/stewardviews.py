"""Antibiotic stewardship screen (version 0.163): antibiotic prescription lines by WHO AWaRe group over a period, the Access share against the
70% line, the Reserve lines for review, and (managers) the drug list where each antibiotic is marked with its group. Clinical staff only."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import abxreview as AR, stewardship as ST

bp = Blueprint("stewardship", __name__)


@bp.get("/stewardship")
@clinical_required
def page():
    from .services.timeutil import now_local
    today = now_local(g.clinic["timezone"]).date()
    start, end = request.args.get("start") or today.replace(day=1).isoformat(), request.args.get("end") or today.isoformat()
    data = None
    try:
        data = ST.report(get_db(), g.clinic, start, end)
    except ST.StewardshipError as exc:
        flash(str(exc), "error")
    return render_template("stewardship.html", r=data, start=start, end=end, drugs=ST.drug_list(get_db(), g.clinic["id"]), groups=ST.GROUPS,
                           target=ST.TARGET)


@bp.post("/stewardship/drug/<int:drug_id>")
@clinical_required
def mark(drug_id):
    db = get_db()
    if not db.execute("SELECT 1 FROM drugs WHERE id = ? AND clinic_id = ?", (drug_id, g.clinic["id"])).fetchone():
        abort(404)
    try:
        ST.set_group(db, g.clinic, g.user, drug_id, request.form.get("group") or "")
        db.commit()
        flash("The antibiotic group is saved.", "ok")
    except ST.StewardshipError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(url_for("stewardship.page"))


# 0.200: antibiotic reviews on the ward
def _ar_words():
    return {"decisions": AR.DECISIONS, "strike_reasons": AR.STRIKE_REASONS, "groups": ST.GROUPS}


def _ar_do(work, done):
    db = get_db()
    try:
        work()
        db.commit()
        flash(done, "ok")
    except AR.ReviewError as exc:
        db.rollback()
        flash(str(exc), "error")
    return redirect(url_for("stewardship.ward"))


@bp.get("/stewardship/ward")
@clinical_required
def ward():
    from .services.timeutil import now_local
    db = get_db()
    today = now_local(g.clinic["timezone"]).date()
    start = (request.args.get("start") or today.replace(day=1).isoformat()).strip()
    end = (request.args.get("end") or today.isoformat()).strip()
    try:
        rep = AR.report(db, g.clinic, start, end)
    except AR.ReviewError as exc:
        flash(str(exc), "error")
        rep = None
    rows = [dict(r, reviews=AR.reviews(db, g.clinic["id"], r["id"])) for r in AR.board(db, g.clinic)]
    return render_template("stewardship_ward.html", rows=rows, rep=rep, start=start, end=end, hours=AR.hours(db, g.clinic["id"]), **_ar_words())


@bp.post("/stewardship/ward/hours")
@clinical_required
def ward_hours():
    return _ar_do(lambda: AR.set_hours(get_db(), g.clinic, g.user, request.form.get("hours", "")), "The review time is saved.")


@bp.post("/stewardship/ward/<int:oid>/review")
@clinical_required
def ward_review(oid):
    if not AR.antibiotic(get_db(), g.clinic["id"], oid):
        abort(404)
    f = request.form
    return _ar_do(lambda: AR.review(get_db(), g.clinic, g.user, oid, f.get("decision"), at=(f.get("at") or "").strip() or None),
                  "The review is recorded.")


@bp.post("/stewardship/ward/review/<int:rid>/strike")
@clinical_required
def ward_strike(rid):
    if not AR.get(get_db(), g.clinic["id"], rid):
        abort(404)
    return _ar_do(lambda: AR.strike(get_db(), g.clinic, g.user, rid, request.form.get("reason")), "The review is struck out.")
