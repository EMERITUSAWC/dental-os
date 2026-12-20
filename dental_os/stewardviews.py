"""Antibiotic stewardship screen (version 0.163): antibiotic prescription lines by WHO AWaRe group over a period, the Access share against the
70% line, the Reserve lines for review, and (managers) the drug list where each antibiotic is marked with its group. Clinical staff only."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import clinical_required
from .db import get_db
from .services import stewardship as ST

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
